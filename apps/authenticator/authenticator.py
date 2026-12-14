"""
Authorization Lambda Handler for SlideRule
"""

import base64
import hashlib
import hmac
import json
import os
import re
import uuid
import boto3
import secrets
import urllib.parse
from datetime import datetime, timedelta, timezone
from abc import ABC, abstractmethod

############################
# GLOBALS
############################

# Configuration from environment variables
DOMAIN = os.environ['DOMAIN']
AUTHENTICATOR_HOSTNAME = os.environ['AUTHENTICATOR_HOSTNAME']
JWT_SIGNING_KEY_ARN = os.environ['JWT_SIGNING_KEY_ARN'] # KMS key ARN for JWT signing (RS256 asymmetric)
HMAC_SIGNING_KEY = os.environ['HMAC_SIGNING_KEY'] # Secrets Manager ARN for HMAC key (OAuth state signing)
TRUSTED_REDIRECT_HOSTS = set(os.environ['TRUSTED_REDIRECT_HOSTS'].split()) # Validated against the redirect_uri to prevent attackers from redirecting tokens to malicious sites
SESSION_TABLE = os.environ['SESSION_TABLE'] # DynamoDB
PROJECT_BUCKET = os.environ["PROJECT_BUCKET"]
USERS_FILENAME = os.environ["USERS_FILENAME"]

# Org roles from lowest to highest; the highest role a user holds determines their scopes and limits
ORG_ROLE_ORDER = ["guest", "affiliate", "member", "developer"]

# Scopes for org roles
ALLOWED_SCOPES = {
    "guest":        {"sliderule:access"},
    "affiliate":    {"sliderule:access", "provisioner:access"},
    "member":       {"sliderule:access", "provisioner:access", "runner:access", "monitor:access"},
    "developer":    {"sliderule:access", "provisioner:access", "runner:access", "monitor:access", "ams:access", "sliderule:admin"},
}

# Default maximum nodes for org roles
DEFAULT_MAX_NODES = {
    "affiliate":    5,
    "member":       10,
    "developer":    100
}

# Default maximum ttl for org roles
DEFAULT_MAX_TTL = {
    "affiliate":    720,
    "member":       720,
    "developer":    525600
}

# Default maximum spot price ($) per hour for org roles
DEFAULT_MAX_SPOT_PRICE = {
    "affiliate":    3.00,
    "member":       20.00,
    "developer":    50.00
}

# JWT configuration
JWT_ALGORITHM = 'RS256'

# Basic Flow Client ID
BASIC_CLIENT_ID = "BASIC"

# OAuth2.1 configuration
ALLOWED_GRANT_TYPES         = {"authorization_code"}
IGNORED_GRANT_TYPES         = {"refresh_token"} # accepted at registration for client compatibility, but not granted
ALLOWED_RESPONSE_TYPES      = {"code"}
ALLOWED_AUTH_METHODS        = {"none"}
ALLOWED_CHALLENGE_METHODS   = {"S256"}
CODE_CHALLENGE_PATTERN      = re.compile(r'[A-Za-z0-9_-]{43}') # base64url SHA-256 without padding
UUID_PATTERN                = re.compile(r'[0-9a-f]{8}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{12}') # str(uuid.uuid4()), used for client ids and codes
CODE_VERIFIER_PATTERN       = re.compile(r'[A-Za-z0-9._~-]{43,128}') # RFC 7636 4.1
MAX_REGISTRATION_BYTES      = 4096 # caps what an unauthenticated caller can write to the session table (billed per KB); the web client sends ~300 bytes
LOGIN_BINDING_COOKIE        = "__Host-sliderule-login" # ties a basic login to the browser that started it (prevents login CSRF)
LOOPBACK_IPS                = ('127.0.0.1', '::1') # loopback redirects may use any port (RFC 8252 7.3); urllib reports [::1] as ::1
LOOPBACK_HOSTS              = ('localhost',) + LOOPBACK_IPS

# HTTP request timeout (seconds) - prevents Lambda from hanging on stalled connections
HTTP_TIMEOUT_SECONDS = 15 # seconds

# Token time to live (hours) - token invalid after this much time past issuance
JWT_EXPIRATION_HOURS = 24 # hours

# Time to live for session state (database entries automatically deleted after this time)
CLIENT_REGISTRATION_TTL = 12 * 60 * 60 # 12 hours (in seconds)
AUTHORIZATION_TTL = 5 * 60 # 5 minutes (in seconds)

# Cache for secrets (Lambda container reuse)
_secrets_cache = {}

# AWS KMS client for JWT signing (initialized lazily for lambda container reuse)
_kms_client = None

# Public half of the JWT signing key (fetched once per lambda container; the key behind an ARN never changes)
_public_key = None

# AWS DynamoDB client (initialized lazily for lambda container reuse)
_dynamodb_client = None

# AWS S3 client (initialized lazily for lambda container reuse)
_s3_client = None

# =============================================================================
# AWS Helper Functions
# =============================================================================

def get_secret(secret_name, as_json=True):
    """
    Retrieve a secret from AWS Secrets Manager.
    as_json=False returns the raw secret string (e.g. the generated HMAC key)
    """
    # since secrets are cached, the secrets manager client is not cached here
    # because this function should only be called on the initial container use
    if secret_name not in _secrets_cache:
        client = boto3.client('secretsmanager')
        response = client.get_secret_value(SecretId=f"{DOMAIN}/{secret_name}")['SecretString']
        _secrets_cache[secret_name] = json.loads(response) if as_json else response
    return _secrets_cache[secret_name]


def get_kms_client():
    """
    Get or create KMS client (cached for Lambda container reuse).
    """
    global _kms_client
    if _kms_client is None:
        _kms_client = boto3.client('kms')
    return _kms_client


def sign_with_kms(message_bytes):
    """
    Sign a message using AWS KMS asymmetric key.

    Uses RSASSA_PKCS1_V1_5_SHA_256 algorithm which corresponds to RS256 in JWT.
    The private key never leaves KMS - signing happens server-side.

    Args:
        message_bytes: The message to sign (bytes)

    Returns:
        The signature as bytes
    """
    kms = get_kms_client()
    response = kms.sign(
        KeyId=JWT_SIGNING_KEY_ARN,
        Message=message_bytes,
        MessageType='RAW',
        SigningAlgorithm='RSASSA_PKCS1_V1_5_SHA_256'
    )
    return response['Signature']


def get_public_key():
    """
    Get the public half of the JWT signing key from KMS (cached for Lambda container reuse).

    Returns a dictionary with the pem, the RSA modulus n and exponent e, and the kid;
    the kid comes only from here, so the JWT header and the JWKS always agree.
    """
    global _public_key
    if _public_key is None:
        response = get_kms_client().get_public_key(KeyId=JWT_SIGNING_KEY_ARN)
        _public_key = parse_rsa_public_key_spki(response["PublicKey"]) | {
            "kid": response["KeyId"].split("/")[-1] # KMS always reports the key ARN (even when given an alias), so this is the key UUID
        }
    return _public_key


def session_store(key, value, ttl):
    """
    Stores a key/value pair into the DynamoDB table
    """
    global _dynamodb_client
    if _dynamodb_client is None:
        _dynamodb_client = boto3.resource('dynamodb')
    table = _dynamodb_client.Table(SESSION_TABLE)
    response = table.put_item(
        Item = {
            "id": key,
            "value": value,
            "ttl": int(datetime.now(timezone.utc).timestamp()) + ttl # seconds
        },
    )
    if response["ResponseMetadata"]["HTTPStatusCode"] != 200:
        raise RuntimeError(f"Failed to store {key}: {response}")
    return response


def session_load(key, with_delete=False):
    """
    Loads a value at key from the DynamoDB table
    """
    global _dynamodb_client
    if _dynamodb_client is None:
        _dynamodb_client = boto3.resource('dynamodb')
    table = _dynamodb_client.Table(SESSION_TABLE)
    # retrieve data at 'key'
    if with_delete: # atomic fetch and delete
        try:
            response = table.delete_item(
                Key={"id": key},
                ConditionExpression = "attribute_exists(id)",
                ReturnValues="ALL_OLD"
            )
        except table.meta.client.exceptions.ConditionalCheckFailedException as e:
            raise RuntimeError(f"Missing session: {key}") from e
        item = response.get("Attributes", {})
    else: # fetch and preserve
        response = table.get_item(Key = {
            "id": key
        })
        item = response.get("Item", {})
    # check response
    if response["ResponseMetadata"]["HTTPStatusCode"] != 200:
        raise RuntimeError(f"Failed to load {key}: {response}")
    # check presence
    if ("ttl" not in item) or ("value" not in item):
        raise RuntimeError(f"Missing session: {key}")
    # check time to live
    now = int(datetime.now(timezone.utc).timestamp())
    expiration = item["ttl"]
    if now > expiration:
        raise RuntimeError(f"Expired value for {key}: {expiration}")
    # return value
    return item["value"]


def get_s3_client():
    """
    Get or create S3 client (cached for Lambda container reuse).
    """
    global _s3_client
    if _s3_client is None:
        _s3_client = boto3.client('s3')
    return _s3_client


def get_user_file(username):
    """
    Retrieve and return dictionary of user attributes for provided user
    """
    s3 = get_s3_client()
    try:
        response = s3.get_object(Bucket=PROJECT_BUCKET, Key=USERS_FILENAME)
        data = json.load(response['Body']).get(username, {})
        return data.get("active", False) and data or None
    except Exception as e:
        print(f"Failed to get the user file: {e}")
        return None


# =============================================================================
# API Gateway Helper Functions
# =============================================================================

def json_response(status_code, body, headers=None):
    """Return a JSON API response with headers."""
    response = {
        'statusCode': status_code,
        'headers': {
            'Content-Type': 'application/json'
        }
    }
    # add base headers
    if headers is not None:
        response['headers'] |= headers
    # add body
    if body is not None:
        response |= {
            'body': json.dumps(body)
        }
    # return full response
    return response


def parse_body(event, formats=("json", "form"), error="invalid_request", max_bytes=None):
    """
    Returns the request body as a dictionary; the body is base64-decoded first if API Gateway
    encoded it, then parsed as JSON and/or form encoding (JSON is tried first when both are allowed)
    """
    # decode the body
    try:
        body = event.get('body') or ''
        if event.get('isBase64Encoded'):
            body = base64.b64decode(body).decode('utf-8')
    except ValueError as e:
        raise OAuthError(400, error, 'request body could not be decoded') from e

    # check size
    if (max_bytes is not None) and (len(body.encode('utf-8')) > max_bytes):
        raise OAuthError(400, error, f'request body must not exceed {max_bytes} bytes')

    # parse the body
    parms = {} if not body else None
    if (parms is None) and ("json" in formats):
        try:
            parms = json.loads(body)
        except ValueError:
            pass # not json, so try form encoding (if allowed)
    if (parms is None) and ("form" in formats):
        parms = dict(urllib.parse.parse_qsl(body))

    # the body must be an object (a JSON array, string, or number is not)
    if not isinstance(parms, dict):
        expected = {"json": "a JSON object", "form": "form encoded"}
        raise OAuthError(400, error, f'request body must be {" or ".join(expected[f] for f in formats)}')
    return parms


def get_cookie(event, name):
    """
    Returns the value of the named request cookie, or None
    (API Gateway payload 2.0 delivers cookies as a list of name=value strings)
    """
    for cookie in event.get('cookies') or []:
        cookie_name, _, value = cookie.partition('=')
        if cookie_name.strip() == name:
            return value.strip()
    return None


def browser_binding(browser_nonce):
    """
    The value a signed state carries to tie a basic login to the browser holding browser_nonce
    """
    return hashlib.sha256(browser_nonce.encode()).hexdigest()


class OAuthError(Exception):
    def __init__(self, status, error, description):
        super().__init__(f"{error}: {description}")
        self.status = status
        self.error = error
        self.description = description
    def response(self):
        return json_response(self.status, {
            'error': self.error,
            'error_description': self.description
        })


class RedirectError(Exception):
    def __init__(self, redirect, error, description, state):
        super().__init__(f"{error}: {description}")
        self.redirect = redirect
        self.error = error
        self.description = description
        self.state = state
    def response(self):
        return redirect_error(self.redirect, self.error, self.description, self.state)


# =============================================================================
# Authentication Provider
# =============================================================================

class AuthProvider(ABC):

    @staticmethod
    @abstractmethod
    def get_user(authorization_str: str) -> str: ...

    @staticmethod
    @abstractmethod
    def get_auth_url(host_state: str) -> dict: ...

    @staticmethod
    @abstractmethod
    def exchange_code_for_token(code: str) -> str: ...


# =============================================================================
# General Helper Functions
# =============================================================================

def contains_scope(scope, allowed_scopes):
    """
    Returns true if every element of scope is one of the allowed scopes
    """
    return set(scope) <= set(allowed_scopes)


def list_intersection(list_1, list_2):
    """
    return list of scopes that are contained in both
    """
    list_intersect = []
    for e in list_1:
        if e in list_2:
            list_intersect.append(e)
    return list_intersect


def has_valid_port(parsed):
    """
    Returns true if the parsed uri has no port or a port from 0-65535; urllib has no
    non-raising check, reading .port raises ValueError for anything else (e.g. ":abc", ":99999")
    """
    try:
        parsed.port
        return True
    except ValueError:
        return False


def matches_registered_redirect(redirect_uri, registered_uris):
    """
    Returns true if redirect_uri exactly matches a registered uri; the one exception
    is a loopback IP redirect, whose port may differ from the registered one because
    native clients get an ephemeral port from the OS when they start (RFC 8252 7.3)
    """
    if redirect_uri in registered_uris:
        return True
    requested = urllib.parse.urlparse(redirect_uri)
    if requested.hostname not in LOOPBACK_IPS:
        return False
    for registered_uri in registered_uris:
        registered = urllib.parse.urlparse(registered_uri)
        if (registered.hostname == requested.hostname) and (requested._replace(netloc='') == registered._replace(netloc='')):
            return True
    return False


def validate_redirect(redirect_uri):
    """
    Checks for valid and accepted redirect
    """
    # type check of parameter
    if not isinstance(redirect_uri, str):
        raise OAuthError(400, 'invalid_redirect_uri', f'invalid type {type(redirect_uri)}')

    # reject backslashes
    if ('\\' in redirect_uri):
        raise OAuthError(400, 'invalid_redirect_uri', f'backslashes are not allowed')

    # parse the redirect uri
    parsed = urllib.parse.urlparse(redirect_uri)
    host = parsed.hostname
    scheme = parsed.scheme.lower() if parsed.scheme else None

    # check parsing
    if (not parsed) or (not host) or (not scheme):
        raise OAuthError(400, 'invalid_redirect_uri', f'failed to parse uri')

    # check scheme
    if scheme not in ('https', 'http'):
        raise OAuthError(400, 'invalid_redirect_uri', f'invalid scheme {scheme}')
    if (scheme == 'http') and (host not in LOOPBACK_HOSTS):
        raise OAuthError(400, 'invalid_redirect_uri', f'invalid host {host}')

    # reject fragments
    if (parsed.fragment):
        raise OAuthError(400, 'invalid_redirect_uri', f'fragments are not allowed')

    # reject forbidden characters
    if ('@' in parsed.netloc):
        raise OAuthError(400, 'invalid_redirect_uri', f'forbidden characters in authority')

    # reject malformed ports
    if not has_valid_port(parsed):
        raise OAuthError(400, 'invalid_redirect_uri', 'invalid port')

    # check for allowed redirect
    host_found = False
    for allowed_host in TRUSTED_REDIRECT_HOSTS:
        if host == allowed_host or host.endswith('.' + allowed_host):
            host_found = True
            break

    # reject unallowed redirects
    if not host_found:
        raise OAuthError(400, 'invalid_redirect_uri', f'redirect not allowed')

    # return parsed uri
    return parsed


# =============================================================================
# HMAC and Public Key Helper Functions
# =============================================================================

def create_signed_state(payload=''):
    """
    Create an HMAC-signed OAuth state parameter for CSRF protection.

    The state includes:
    - A random nonce for uniqueness
    - A timestamp for expiration checking
    - Optional redirect URI
    - HMAC signature to prevent tampering

    Format: {nonce}:{timestamp}:{payload}:{signature}

    Args:
        payload: Can be used for frontend redirect URI to include in state

    Returns:
        A signed state string
    """
    signing_key = get_secret(HMAC_SIGNING_KEY, as_json=False)
    nonce = secrets.token_urlsafe(16)
    timestamp = str(int(datetime.now(timezone.utc).timestamp()))

    # Create message to sign
    message = f"{nonce}:{timestamp}:{payload}"

    # Create HMAC signature
    signature = hmac.new(
        signing_key.encode(),
        message.encode(),
        hashlib.sha256
    ).hexdigest()

    return f"{message}:{signature}"


def verify_signed_state(state):
    """
    Verify an HMAC-signed OAuth state parameter.

    Checks:
    - HMAC signature is valid (prevents tampering)
    - Timestamp is within AUTHORIZATION_TTL (prevents replay)

    Args:
        state: The state string from the OAuth callback

    Returns:
        payload string
    """
    # Parse state into components
    parts = state.split(':') if isinstance(state, str) else []
    if len(parts) < 4:
        raise OAuthError(400, "invalid_request", "missing or malformed state")
    nonce = parts[0]
    timestamp_str = parts[1]
    payload = ":".join(parts[2:-1])
    provided_signature = parts[-1]

    # Verify HMAC signature
    signing_key = get_secret(HMAC_SIGNING_KEY, as_json=False)
    message = f"{nonce}:{timestamp_str}:{payload}"
    expected_signature = hmac.new(
        signing_key.encode(),
        message.encode(),
        hashlib.sha256
    ).hexdigest()

    if not hmac.compare_digest(provided_signature.encode(), expected_signature.encode()):
        raise OAuthError(400, "invalid_request", "invalid state signature")

    # Check timestamp expiration
    timestamp = int(timestamp_str)
    now = int(datetime.now(timezone.utc).timestamp())
    if now - timestamp > AUTHORIZATION_TTL:
        raise OAuthError(400, "invalid_request", "expired state")

    # Success
    return payload


def verify_code_challenge(code_verifier, code_challenge):
    """
    PKCE verification of code challenge
    """
    digest = hashlib.sha256(code_verifier.encode('ascii')).digest()
    expected_challenge = base64.urlsafe_b64encode(digest).rstrip(b'=').decode()
    return hmac.compare_digest(expected_challenge, code_challenge)


def parse_rsa_public_key_spki(der_bytes):
    """
    Parse DER-encoded RSA SubjectPublicKeyInfo returned by KMS.get_public_key()
    to extract PEM, RSA modulus n, and exponent e
    """
    # import dependencies needed for just this function
    from pyasn1.codec.der import decoder
    from pyasn1_modules.rfc2459 import SubjectPublicKeyInfo
    from pyasn1_modules.rfc2437 import RSAPublicKey
    # parse top-level SubjectPublicKeyInfo
    spki, _ = decoder.decode(der_bytes, asn1Spec=SubjectPublicKeyInfo())
    # extract the inner RSAPublicKey DER
    rsa_der = spki['subjectPublicKey'].asOctets()
    # parse actual RSA key
    rsa_key, _ = decoder.decode(rsa_der, asn1Spec=RSAPublicKey())
    n = int(rsa_key['modulus'])
    e = int(rsa_key['publicExponent'])
    # convert SPKI to PEM
    pem = (
        "-----BEGIN PUBLIC KEY-----\n" +
        base64.encodebytes(der_bytes).decode().replace("\n", "") +
        "\n-----END PUBLIC KEY-----\n"
    )
    # return
    return {"pem": pem, "n": n, "e": e}


# =============================================================================
# Business Logic for Generating Tokens and Metadata
# =============================================================================

def generate_audience_list(clusters, org_roles, scope):
    """
    Returns a list of services user has access to.
    """
    # Initialize allowed services
    audiences = []

    # Provide member services
    if 'provisioner:access' in scope: # access to provisioner
        audiences.append('provisioner')
    if 'runner:access' in scope: # access to runner
        audiences.append('runner')
    if 'monitor:access' in scope: # access to cluster monitor
        audiences.append('monitor')
    if 'ams:access' in scope: # access to asset metadata system
        audiences.append('ams')
    if 'sliderule:access' in scope: # access to cluster
        audiences.append('sliderule') # anyone with cluster access can use clusters deployed with IsPublic
        if clusters: # all members can access services at subdomains tied to these clusters
            audiences.extend(clusters)
        if ("developer" in org_roles) and ('sliderule:admin' in scope): # developers can access all clusters
            audiences.append('*')

    # Return list of audiences
    return audiences


def create_auth_token(metadata):
    """
    Create a minimal signed JWT containing only server-essential fields.
    This token is validated server-side only; clients should treat it as opaque.
    """
    # Build JWT header
    header = {
        'alg': JWT_ALGORITHM,
        'typ': 'JWT',
        'kid': get_public_key()["kid"]
    }

    # Helper function
    def base64url_encode(data):
        return base64.urlsafe_b64encode(data).rstrip(b'=').decode('ascii')

    # Encode header and payload (base64url without padding)
    header_b64 = base64url_encode(json.dumps(header, separators=(',', ':')).encode('utf-8'))
    payload_b64 = base64url_encode(json.dumps(metadata, separators=(',', ':')).encode('utf-8'))

    # Create signing input
    signing_input = f"{header_b64}.{payload_b64}"

    # Sign with KMS (RS256 = RSASSA-PKCS1-v1_5 using SHA-256)
    signature = sign_with_kms(signing_input.encode('utf-8'))
    signature_b64 = base64url_encode(signature)

    # Assemble final JWT
    token = f"{signing_input}.{signature_b64}"
    return token


def authorize_user(username, scope, allowed_org_roles):
    """
    Build the authorization token and metadata for the user
    """
    # get user info (USERS_FILENAME)
    user_info = get_user_file(username) or {
        "org_roles": ["guest"],
        "clusters": []
    }

    # get organizational roles
    org_roles = user_info['org_roles']
    org_roles = list_intersection(org_roles, allowed_org_roles)
    if len(org_roles) == 0: # downgrade to guest
        org_roles = ["guest"]
    primary_role = max(org_roles, key=ORG_ROLE_ORDER.index)

    # restrict scope to those allowed
    scope = list_intersection(scope, ALLOWED_SCOPES[primary_role])

    # get allowed clusters
    clusters = user_info['clusters']

    # build audience list (JWT claim)
    audience_list = generate_audience_list(clusters, org_roles, scope)

    # token expiration based on JWT_EXPIRATION_HOURS config (JWT claim)
    now = datetime.now(timezone.utc)
    expiration = now + timedelta(hours=JWT_EXPIRATION_HOURS)

    # build metadata dictionary
    metadata = {
        'org_roles': org_roles,
        'sub': username,
        'aud': audience_list,
        'org': "SlideRuleEarth",
        'iat': int(now.timestamp()),
        'exp': int(expiration.timestamp()),
        'iss': f"https://{AUTHENTICATOR_HOSTNAME}",
        'max_nodes': user_info.get("max_nodes", DEFAULT_MAX_NODES.get(primary_role, 0)),
        'max_ttl': user_info.get("max_ttl", DEFAULT_MAX_TTL.get(primary_role, 0)),
        'max_spot_price': user_info.get("max_spot_price", DEFAULT_MAX_SPOT_PRICE.get(primary_role, 0))
    }

    # Create minimal signed JWT token (only server-essential fields)
    auth_token = create_auth_token(metadata=metadata)

    # Return artifacts
    return auth_token, metadata


# =============================================================================
# Oauth 2.1 Login Flow
# =============================================================================

def handle_register(event):
    """
    Dynamic Client Registration endpoint per RFC 7591.
    Validate and store client metadata (RFC 7591 requires a JSON body)
    """
    # get request parameters (size capped, since an unauthenticated caller is writing to the session table)
    parms = parse_body(event, formats=("json",), error='invalid_client_metadata', max_bytes=MAX_REGISTRATION_BYTES)

    # pull out the individual parameters
    redirect_uris       = parms.get('redirect_uris', [])
    client_name         = parms.get('client_name', 'Unknown Client')
    grant_types         = parms.get('grant_types', ['authorization_code']) # default per RFC 7591
    response_types      = parms.get('response_types', ['code']) # defaults to ["code"] per RFC 7591; must be ["code"] for OAuth 2.1 as ["token"] (implicit) is not allowed
    auth_method         = parms.get('token_endpoint_auth_method', 'none')
    challenge_method    = parms.get('code_challenge_method', 'S256')
    scope               = parms.get('scope', ' '.join(ALLOWED_SCOPES["guest"])) # optional per the standard
    provider            = parms.get('provider', 'github') # optional

    # check redirect_uris
    if not isinstance(redirect_uris, list) or len(redirect_uris) == 0:
        raise OAuthError(400, 'invalid_redirect_uri', 'redirect_uris must be a non-empty array')

    # validate each redirect uri
    for redirect_uri in redirect_uris:
        validate_redirect(redirect_uri)

    # check client_name
    if not isinstance(client_name, str) or len(client_name) > 200:
        raise OAuthError(400, 'invalid_client_metadata', 'client_name must be a string under 200 chars')

    # check grant_types
    if not isinstance(grant_types, list) or not all(isinstance(g, str) for g in grant_types) or len(set(grant_types) - ALLOWED_GRANT_TYPES - IGNORED_GRANT_TYPES) > 0:
        raise OAuthError(400, 'invalid_client_metadata', f'invalid grant types: {grant_types}')

    # build grant types
    grant_types = [g for g in grant_types if g in ALLOWED_GRANT_TYPES]
    if not grant_types:
        raise OAuthError(400, 'invalid_client_metadata', f'grant types must include: {sorted(ALLOWED_GRANT_TYPES)}')

    # check response_types
    if not isinstance(response_types, list) or not all(isinstance(r, str) for r in response_types) or len(set(response_types) - ALLOWED_RESPONSE_TYPES) > 0:
        raise OAuthError(400, 'invalid_client_metadata', f'invalid response types: {response_types}')

    # check token_endpoint_auth_method
    if auth_method not in ALLOWED_AUTH_METHODS:
        raise OAuthError(400, 'invalid_client_metadata', f'Unsupported token_endpoint_auth_method: {auth_method}')

    # check code_challenge_method
    if challenge_method not in ALLOWED_CHALLENGE_METHODS:
        raise OAuthError(400, 'invalid_client_metadata', f'Unsupported code_challenge_method: {challenge_method}, only S256 is supported')

    # check scope
    if not isinstance(scope, str):
        raise OAuthError(400, 'invalid_client_metadata', 'scope must be a space-separated string')
    elif not contains_scope(scope.split(), ALLOWED_SCOPES["member"]):
        raise OAuthError(400, 'invalid_client_metadata', 'invalid scope')

    # generate client credentials
    client_id = str(uuid.uuid4()) # stable, unique, and unguessable
    now = int(datetime.now(timezone.utc).timestamp()) # time of issuance

    # create client record
    client_record = {
        'client_id':                    client_id,
        'client_id_issued_at':          now,
        'client_name':                  client_name,
        'redirect_uris':                redirect_uris,
        'grant_types':                  grant_types,
        'response_types':               response_types,
        'token_endpoint_auth_method':   auth_method,
        'code_challenge_method':        challenge_method,
        'scope':                        scope,
        'provider':                     provider
    }

    # store client record
    session_store(client_id, client_record, CLIENT_REGISTRATION_TTL)

    # 201 Created — not 200.  RFC 7591 is explicit about this.
    return json_response(201, client_record, headers={
        "Cache-Control": "no-store" # never cache registration responses
    })


def handle_login(event, auth_providers):
    """
    Handle login via OAuth2.1.
    """
    # Get query parameters
    parms                   = event.get('queryStringParameters') or {}
    response_type           = parms.get("response_type")
    client_id               = parms.get("client_id")
    redirect_uri            = parms.get("redirect_uri")
    client_state            = parms.get("state") or ""
    scope                   = parms.get("scope", "") # optional per the standard
    code_challenge          = parms.get("code_challenge")
    code_challenge_method   = parms.get("code_challenge_method")

    # validate redirect
    validate_redirect(redirect_uri)

    # check client id
    if not client_id:
        raise OAuthError(400, "invalid_request", "missing client_id")
    if not isinstance(client_id, str) or not UUID_PATTERN.fullmatch(client_id): # client ids are only ever uuids, so the key cannot reach a challenge or code record
        raise OAuthError(401, "invalid_client", "malformed client_id")

    # get client session
    try:
        session = session_load(client_id)
    except RuntimeError as e:
        raise OAuthError(401, "invalid_client", "unknown or expired client") from e

    # check redirect matches session
    if not matches_registered_redirect(redirect_uri, session["redirect_uris"]):
        raise OAuthError(400, "invalid_request", "invalid redirect_uri")

    # check response type
    if response_type not in session["response_types"]:
        raise RedirectError(redirect_uri, "unsupported_response_type", f"invalid response type: {response_type}", client_state)

    # check code challenge
    if code_challenge_method != session["code_challenge_method"]:
        raise RedirectError(redirect_uri, "invalid_request", f"invalid code challenge method: {code_challenge_method}", client_state)
    if not isinstance(code_challenge, str) or not CODE_CHALLENGE_PATTERN.fullmatch(code_challenge):
        raise RedirectError(redirect_uri, "invalid_request", "missing or malformed code_challenge", client_state)

    # check scope (defaults to registered scope)
    registered_scope = session["scope"].split()
    requested_scope = scope.split() or registered_scope
    for s in requested_scope:
        if s not in registered_scope:
            raise RedirectError(redirect_uri, "invalid_scope", f"invalid scope: {s}", client_state)

    # retrieve provider
    auth_provider = auth_providers.get(session["provider"])
    if not auth_provider:
        raise OAuthError(401, 'invalid_client', f'invalid provider: {session["provider"]}')

    # store the code challenge associated with this authorization request
    # (keyed per request so concurrent logins with the same client cannot replace each other's challenge)
    request_id = str(uuid.uuid4())
    session_store(f"{client_id}/challenge/{request_id}", {
        "code_challenge": code_challenge,
        "redirect_uri": redirect_uri,
        "scope": requested_scope
    }, AUTHORIZATION_TTL)

    # Create HMAC-signed state for CSRF protection
    # the state includes the request id, the redirect_uri securely encoded,
    # and the original state provided by the client
    redirect_uri_b64 = base64.urlsafe_b64encode(redirect_uri.encode()).decode()
    host_state = create_signed_state(f"{client_id}:{request_id}:{redirect_uri_b64}:{client_state}")

    # Build authorization URL
    return auth_provider.get_auth_url(host_state)


def handle_basic_login(event, auth_provider: AuthProvider):
    """
    Initiate basic OAuth 2.0 flow.
    """
    # Get query parameters
    parms = event.get('queryStringParameters') or {}
    redirect_uri = parms.get('redirect_uri')

    # validate redirect
    validate_redirect(redirect_uri)

    # Bind the login to this browser (login CSRF): the browser keeps a random value in a
    # cookie, and the signed state carries its hash in place of a request id, so the callback
    # only completes in the browser that started the login (basic flow has no client state)
    browser_nonce = secrets.token_urlsafe(32)
    redirect_uri_b64 = base64.urlsafe_b64encode(redirect_uri.encode()).decode()
    state = create_signed_state(f"{BASIC_CLIENT_ID}:{browser_binding(browser_nonce)}:{redirect_uri_b64}:")

    # return authorization url (host-only cookie, sent back the top-level redirect to the callback)
    response = auth_provider.get_auth_url(state)
    response['headers']['Set-Cookie'] = f'{LOGIN_BINDING_COOKIE}={browser_nonce}; Path=/; Secure; HttpOnly; SameSite=Lax; Max-Age={AUTHORIZATION_TTL}'
    return response


def handle_callback(event, auth_provider: AuthProvider):
    """
    Handle OAuth callback.
    Exchange code for token, build metadata, redirect to frontend.
    Security: Validates HMAC-signed state parameter to prevent CSRF attacks.
    """
    parms               = event.get('queryStringParameters') or {}
    auth_code           = parms.get('code')
    host_state          = parms.get('state')
    error               = parms.get('error')
    error_description   = parms.get('error_description')

    # errors cannot be redirected until the state and redirect uri are validated
    payload = verify_signed_state(host_state) # verify state parameter FIRST (CSRF protection)
    client_id, request_id, redirect_uri_b64, client_state = payload.split(":", 3)
    redirect_uri = base64.urlsafe_b64decode(redirect_uri_b64.encode()).decode()

    # check redirect
    validate_redirect(redirect_uri)

    # check a basic login was started by this browser (login CSRF)
    if client_id == BASIC_CLIENT_ID:
        browser_nonce = get_cookie(event, LOGIN_BINDING_COOKIE)
        if (not browser_nonce) or (not hmac.compare_digest(browser_binding(browser_nonce), request_id)):
            raise OAuthError(400, "invalid_request", "login was not started in this browser")

    # check OAuth errors
    if error:
        return redirect_error(redirect_uri, error, error_description or error, client_state)

    # check code was returned
    if not auth_code:
        return redirect_error(redirect_uri, "server_error", "no authorization code received", client_state)

    # check and branch to basic flow
    if client_id == BASIC_CLIENT_ID:

        # authenticate user (gets token and ignores metadata)
        access_token = auth_provider.exchange_code_for_token(auth_code)
        username = auth_provider.get_user(f'Bearer {access_token}')
        token, _ = authorize_user(username, ALLOWED_SCOPES["member"], ["member"])

        # redirect to frontend with JWT in cookie
        return redirect_to_frontend(redirect_uri, cookie=token)

    # get the challenge for this authorization request (and delete so it cannot be reused)
    try:
        session_challenge = session_load(f"{client_id}/challenge/{request_id}", with_delete=True)
    except RuntimeError as e: # missing or expired; any other failure (e.g. DynamoDB unavailable) is a server error
        raise RedirectError(redirect_uri, "invalid_request", "unknown, expired, or already used authorization request", client_state) from e

    # check redirect_uri (should match because we are the ones that stored it both places)
    if redirect_uri != session_challenge["redirect_uri"]:
        raise RedirectError(redirect_uri, "invalid_request", f"Mismatched redirect uri: {redirect_uri}", client_state)

    # construct scope of authorization request
    scope = session_challenge["scope"]

    # check rules for scope
    if not contains_scope(scope, ALLOWED_SCOPES["member"]):
        raise RedirectError(redirect_uri, "invalid_scope", f"Invalid scope: {scope}", client_state)

    # generate unique code to return back to client
    client_code = str(uuid.uuid4())

    # store token and metadata associated with session
    try:
        session_store(f"{client_id}/{client_code}", {
            "auth_code": auth_code,
            "scope": scope,
            "code_challenge": session_challenge["code_challenge"],
            "redirect_uri": redirect_uri
        }, AUTHORIZATION_TTL)
    except Exception as e:
        raise RedirectError(redirect_uri, "server_error", "error during callback", client_state) from e

    # redirect to frontend with code in parameters
    callback_parms = {'code': client_code}
    if client_state:
        callback_parms['state'] = client_state
    return redirect_to_frontend(redirect_uri, parms=callback_parms)


def handle_token(event, auth_providers):
    """
    Final stage of authorization where client exchanges code for token.
    """
    # token requests must be a POST with a form encoded body (RFC 6749 3.2), which keeps
    # the code and code_verifier out of URLs and therefore out of access logs
    method = event.get('requestContext', {}).get('http', {}).get('method')
    if method != 'POST':
        raise OAuthError(405, "invalid_request", "token requests must use POST")
    parms = parse_body(event, formats=("form",))

    # pull out individual parameters
    grant_type      = parms.get('grant_type')
    client_code     = parms.get('code')
    redirect_uri    = parms.get('redirect_uri')
    client_id       = parms.get('client_id')
    code_verifier   = parms.get('code_verifier')

    # check the request before anything else, so a malformed request does not load client or code
    if not grant_type:
        raise OAuthError(400, "invalid_request", "missing grant_type")
    if grant_type not in ALLOWED_GRANT_TYPES:
        raise OAuthError(400, "unsupported_grant_type", f"unsupported grant type: {grant_type}")
    if not isinstance(client_code, str) or not UUID_PATTERN.fullmatch(client_code): # codes are only ever uuids, so the key cannot reach a challenge or client record
        raise OAuthError(400, "invalid_grant", "missing or malformed code")
    if not isinstance(code_verifier, str) or not CODE_VERIFIER_PATTERN.fullmatch(code_verifier):
        raise OAuthError(400, "invalid_request", "missing or malformed code_verifier")
    if not client_id:
        raise OAuthError(400, "invalid_request", "missing client_id")
    if not isinstance(client_id, str) or not UUID_PATTERN.fullmatch(client_id): # client ids are only ever uuids, so the key cannot reach a challenge or code record
        raise OAuthError(401, "invalid_client", "malformed client_id")

    # get client session
    try:
        session = session_load(client_id)
    except RuntimeError as e:
        raise OAuthError(401, "invalid_client", "unknown or expired client") from e

    # check grant type allowed by session
    if grant_type not in session["grant_types"]:
        raise OAuthError(400, "unauthorized_client", f"client not registered for grant type: {grant_type}")

    # retrieve provider
    auth_provider = auth_providers.get(session["provider"])
    if not auth_provider:
        raise OAuthError(401, 'invalid_client', f'invalid provider: {session["provider"]}')

    # get code (deleted on load, so it cannot be retried even if the checks below fail)
    try:
        session_code = session_load(f"{client_id}/{client_code}", with_delete=True)
    except RuntimeError as e:
        raise OAuthError(400, "invalid_grant", "unknown, expired, or already used code") from e

    # verify redirect uri
    if session_code["redirect_uri"] != redirect_uri:
        raise OAuthError(400, "invalid_grant", "redirect_uri does not match the authorization request")

    # verify challenge
    if not verify_code_challenge(code_verifier, session_code["code_challenge"]):
        raise OAuthError(400, "invalid_grant", "code_verifier does not match the code_challenge")

    # grant token
    if grant_type == "authorization_code":
        # authenticate user (gets token and metadata)
        # note that scope is created in the above callback and verified there
        access_token = auth_provider.exchange_code_for_token(session_code["auth_code"])
        username = auth_provider.get_user(f'Bearer {access_token}')
        token, metadata = authorize_user(username, session_code["scope"], ["guest", "affiliate", "member"])
    else:
        raise OAuthError(400, "unsupported_grant_type", f"unsupported grant type: {grant_type}")

    # build user interface hints
    info = {
        'username': metadata['sub'],
        'isOrgMember': 'true' if ('member' in metadata["org_roles"]) else 'false',
        'isOrgOwner': 'true' if ("developer" in metadata["org_roles"]) else 'false',
        'org': metadata['org'],
        'orgRoles': ','.join(metadata['org_roles']),
        'tokenIssuedAt': str(metadata['iat']),
        'tokenExpiresAt': str(metadata['exp']),
        'tokenIssuer': metadata['iss']
    }

    # return token response (never cached, RFC 6749 5.1)
    return json_response(200, {
        "access_token": token,
        "token_type": "Bearer",
        "expires_in": JWT_EXPIRATION_HOURS * 60 * 60,
        "scope": " ".join(session_code["scope"]),
        "info": info
    }, headers={
        "Cache-Control": "no-store"
    })


def redirect_to_frontend(redirect_uri, parms=None, cookie=None):
    """
    Validate that a redirect URI points to an allowed domain with a safe scheme.
    Prevents open redirect attacks where an attacker could redirect the JWT token
    to a malicious site. Respond with fully built redirection url to frontend.

    Security checks:
    - Host must be unambiguous (no backslashes, userinfo, or fragment)
    - Scheme must be https (or http only for localhost/127.0.0.1)
    """
    # Validate uri host and scheme (should be redundant with earlier checks but is a final catch-all before redirecting)
    parsed = validate_redirect(redirect_uri)

    # Return response
    if parms:
        # replace (rather than duplicate) any of these parameters already in the registered uri
        query = [(k, v) for k, v in urllib.parse.parse_qsl(parsed.query, keep_blank_values=True) if k not in parms] + list(parms.items())
        location = urllib.parse.urlunparse(parsed._replace(query=urllib.parse.urlencode(query)))
        return json_response(302, None, headers={
            'Location': location,
            'Cache-Control': 'no-cache, no-store, must-revalidate'
        })
    elif cookie:
        return json_response(302, None, headers={
            'Location': f"{redirect_uri}",
            'Cache-Control': 'no-cache, no-store, must-revalidate',
            'Set-Cookie': f'token={cookie}; Domain=.{DOMAIN}; Path=/; Secure; HttpOnly; SameSite=Lax; Max-Age={int(JWT_EXPIRATION_HOURS * 60 * 60)}'
        })
    else:
        return json_response(302, None, headers={
            'Location': f"{redirect_uri}",
            'Cache-Control': 'no-cache, no-store, must-revalidate'
        })


def redirect_error(redirect_uri, error, description, state):
    """
    Redirect an OAuth error back to a validated client redirect uri (RFC 6749 4.1.2.1)
    """
    parms = {'error': error, 'error_description': description}
    if state:
        parms['state'] = state
    return redirect_to_frontend(redirect_uri, parms=parms)


# =============================================================================
# PAT key login
# =============================================================================

def handle_pat_login(event, auth_provider: AuthProvider):
    """
    Handle login via Personal Access Token (PAT).
    Client sends their PAT, and we verify it and return JWT and metadata.
    """
    # Parse request body
    parms = parse_body(event)

    pat = parms.get('pat')
    if not pat:
        raise OAuthError(400, 'missing_pat', 'Personal Access Token (pat) is required')

    # Authenticate user to get your own session token/metadata
    username = auth_provider.get_user(f'token {pat}')
    token, metadata = authorize_user(username, ALLOWED_SCOPES["member"], ["guest", "affiliate", "member"])
    return json_response(200, {
        'status': 'success',
        'token': token,
        'metadata': metadata
    }, headers={
        "Cache-Control": "no-store" # never cache token responses (RFC 6749 5.1)
    })


# =============================================================================
# Refresh tokens - TODO: revisit
# =============================================================================

def handle_refresh(event):
    """Handle JWT refresh requests"""
    raise OAuthError(401, "token_refresh_failed", "refresh is not supported at this time")


# =============================================================================
# Public Key / JWKS endpoints (for JWT verification)
# =============================================================================

def handle_pem(event):
    """
    Return the public key in PEM format (needed by HAProxy).
    """
    # get public key
    parsed = get_public_key()

    # return response (must be manually returned because pem is NOT json)
    return {
        "statusCode": 200,
        "headers": {
            "Content-Type": "text/plain",
            "Cache-Control": "public, max-age=3600"
        },
        "body": parsed["pem"]
    }


def handle_jwks(event):
    """
    Return the public key in JWKS (JSON Web Key Set) format.

    GET /.well-known/jwks.json

    JWKS is the standard format for distributing public keys for JWT verification.
    This format is compatible with most JWT libraries and OIDC implementations.
    """
    # base64url-encode an unsigned big integer
    def b64url_uint(n):
        return base64.urlsafe_b64encode(n.to_bytes((n.bit_length() + 7) // 8, "big")).rstrip(b"=").decode()

    # get public key
    parsed = get_public_key()
    jwk = {
        "kty": "RSA",
        "alg": "RS256",
        "use": "sig",
        "kid": parsed["kid"],
        "n": b64url_uint(parsed["n"]),
        "e": b64url_uint(parsed["e"]),
    }

    # return response
    return json_response(200, {"keys": [jwk]}, headers={
        "Cache-Control": "public, max-age=3600"
    })


# =============================================================================
# Discovery Documents
# =============================================================================

def discovery_metadata():
    """
    Authorization server metadata shared by both discovery documents, so they cannot disagree
    """
    base_url = f"https://{AUTHENTICATOR_HOSTNAME}"
    return {
        "issuer": base_url, # Validates that the metadata document it received came from the expected AS (prevents AS mix-up attacks).
        "authorization_endpoint": f"{base_url}/auth/login", # Used by client as log in destination. Required for authorization_code grant.
        "token_endpoint": f"{base_url}/auth/token", # Used by client for POSTs to exchange a code for a token.
        "registration_endpoint": f"{base_url}/auth/register", # Dynamic client registration (RFC 7591)
        "jwks_uri": f"{base_url}/.well-known/jwks.json", # fetching public key to verify JWT signatures
        "response_types_supported": sorted(ALLOWED_RESPONSE_TYPES), # Only "code" for OAuth 2.1 (implicit/"token" is removed).
        "grant_types_supported": sorted(ALLOWED_GRANT_TYPES),
        "scopes_supported": sorted(ALLOWED_SCOPES["member"]), # only support member-level and third-party scopes for dynamically registered clients (sorted, so the document is the same in every container)
        "token_endpoint_auth_methods_supported": sorted(ALLOWED_AUTH_METHODS), # "none" means no client_secret — authentication is handled by PKCE instead
        "code_challenge_methods_supported": sorted(ALLOWED_CHALLENGE_METHODS), # S256 only — "plain" is removed in OAuth 2.1
    }


def handle_openid(event):
    """
    Serve OpenID Connect discovery; API Gateway JWT authorizers (e.g. the provisioner's)
    find jwks_uri through this document, so it must exist even though no ID tokens are issued
    """
    body = discovery_metadata() | {
        # required by OpenID Connect Discovery 1.0, so present here only; SlideRule issues access tokens, not ID tokens
        "subject_types_supported": ["public"],
        "id_token_signing_alg_values_supported": [JWT_ALGORITHM],
    }
    return json_response(200, body, headers={
        "Cache-Control": "public, max-age=3600"
    })


def handle_authorization_server(event):
    """
    Serve OAuth 2.0 Authorization Server Metadata per RFC 8414.
    """
    return json_response(200, discovery_metadata(), headers={
        "Cache-Control": "public, max-age=3600"
    })
