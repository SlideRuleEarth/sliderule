"""
Offline tests for the Earthdata Login provider; needs no AWS resources or EDL access:
    pixi run pytest tests/test_edl_oauth.py
"""

import os
import json
import base64
from urllib.parse import urlparse, parse_qsl
from unittest import mock
import pytest

# authenticator reads these at import; only fill them in when run standalone
for name, value in {
    "DOMAIN":                   "localhost",
    "AUTHENTICATOR_HOSTNAME":   "login.slideruleearth.io",
    "JWT_SIGNING_KEY_ARN":      "test-jwt-key",
    "HMAC_SIGNING_KEY_ARN":     "test-hmac-key",
    "TRUSTED_REDIRECT_HOSTS":   "localhost",
    "SESSION_TABLE":            "test-table",
    "PROJECT_BUCKET":           "test-bucket",
    "USERS_FILENAME":           "test-users.json",
    "EDL_CLIENT_SECRET_NAME":   "test/edl-client",
}.items():
    os.environ.setdefault(name, value)

import authenticator
import edl_oauth
from edl_oauth import EDLAuthProvider
import requests

# #######################
# Globals
# #######################

EDL_CLIENT = {"id": "edl-client-id", "secret": "edl-client-password"}
CALLBACK = "https://login.slideruleearth.io/auth/edl/callback"

# #######################
# Fixtures
# #######################

@pytest.fixture(autouse=True)
def edl_config(monkeypatch):
    monkeypatch.setattr(edl_oauth, "EDL_CLIENT_SECRET_NAME", "test/edl-client")
    monkeypatch.setattr(edl_oauth, "EDL_URL", "https://urs.earthdata.nasa.gov")
    monkeypatch.setattr(authenticator, "AUTHENTICATOR_HOSTNAME", "login.slideruleearth.io")
    monkeypatch.setattr(authenticator, "get_secret", lambda name, as_json=True: {"test/edl-client": EDL_CLIENT}[name])

def edl_response(monkeypatch, status, body):
    """
    Fake EDL answering every POST with status and body (a dict for JSON, a str for plain text)
    """
    response = mock.MagicMock(status_code=status, text=body if isinstance(body, str) else json.dumps(body))
    if isinstance(body, dict):
        response.json.return_value = body
    else:
        response.json.side_effect = ValueError("not json")
    post = mock.MagicMock(return_value=response)
    monkeypatch.setattr(edl_oauth.requests, "post", post)
    return post

# #######################
# Test Functions
# #######################

def test_provider_instantiates():
    EDLAuthProvider()

# step 2 - authentication redirect
def test_auth_url():
    rsps = EDLAuthProvider.get_auth_url("signed-state")
    assert rsps["statusCode"] == 302
    location = urlparse(rsps["headers"]["Location"])
    assert f"{location.scheme}://{location.netloc}{location.path}" == "https://urs.earthdata.nasa.gov/oauth/authorize"
    assert dict(parse_qsl(location.query)) == {"client_id": "edl-client-id", "response_type": "code", "redirect_uri": CALLBACK, "state": "signed-state"}

# step 8 - token request
def test_exchange_code_for_token(monkeypatch):
    post = edl_response(monkeypatch, 200, {"access_token": "edl-access-token", "token_type": "Bearer", "expires_in": 3600})
    assert EDLAuthProvider.exchange_code_for_token("edl-code") == "edl-access-token"
    args, kwargs = post.call_args
    assert args[0] == "https://urs.earthdata.nasa.gov/oauth/token"
    assert kwargs["auth"] == ("edl-client-id", "edl-client-password") # HTTP Basic, i.e. "Basic base64(uid:password)"
    assert kwargs["data"] == {"grant_type": "authorization_code", "code": "edl-code", "redirect_uri": CALLBACK}

def test_basic_auth_header_matches_edl_documentation():
    prepared = requests.Request("POST", "https://urs.earthdata.nasa.gov/oauth/token", auth=("uid", "passwd")).prepare()
    assert prepared.headers["Authorization"] == "Basic " + base64.b64encode(b"uid:passwd").decode()

@pytest.mark.parametrize("status, body", [
    (400, {"error": "invalid_code", "error_description": "Authorization code is not valid"}),   # what EDL returns
    (401, {"error": "invalid_code", "error_description": "Authorization code is not valid"}),
    (400, {"error": "invalid_grant", "error_description": "Invalid authorization code"}),       # the OAuth standard
])
def test_exchange_rejected_code(monkeypatch, status, body):
    edl_response(monkeypatch, status, body)
    with pytest.raises(authenticator.OAuthError) as e:
        EDLAuthProvider.exchange_code_for_token("expired-code")
    assert (e.value.status, e.value.error) == (400, "invalid_grant")

@pytest.mark.parametrize("status, body", [
    (401, "HTTP Basic: Access denied.\n"),                                       # wrong application credentials (what EDL actually returns)
    (400, {"error": "invalid_request", "error_description": "redirect_uri mismatch"}),
    (200, {"token_type": "Bearer"}),                                             # no access token
])
def test_exchange_configuration_errors(monkeypatch, status, body):
    edl_response(monkeypatch, status, body)
    with pytest.raises(RuntimeError):
        EDLAuthProvider.exchange_code_for_token("edl-code")

def test_exchange_edl_unavailable(monkeypatch):
    edl_response(monkeypatch, 503, "Service Unavailable")
    with pytest.raises(requests.HTTPError):
        EDLAuthProvider.exchange_code_for_token("edl-code")

# identifying the user
@pytest.mark.parametrize("authorization", ["Bearer edl-access-token", "token edl-access-token"])
def test_get_user(monkeypatch, authorization):
    post = edl_response(monkeypatch, 200, {"uid": "edl_user"})
    assert EDLAuthProvider.get_user(authorization) == "edl:edl_user" # prefixed, so EDL and GitHub accounts can never share a name
    args, kwargs = post.call_args
    assert args[0] == "https://urs.earthdata.nasa.gov/oauth/tokens/user"
    assert kwargs["data"] == {"token": "edl-access-token", "client_id": "edl-client-id"}

@pytest.mark.parametrize("status, body", [
    (403, {"error": "invalid_client_id", "error_description": "This Client ID is not valid for this token"}), # what EDL returns for a foreign or bogus token
    (401, {"error": "invalid_token"}),
])
def test_get_user_rejected_token(monkeypatch, status, body):
    edl_response(monkeypatch, status, body)
    with pytest.raises(authenticator.OAuthError) as e:
        EDLAuthProvider.get_user("Bearer bad-token")
    assert (e.value.status, e.value.error) == (401, "invalid_token")

@pytest.mark.parametrize("authorization", ["Bearer", "Bearer ", ""])
def test_get_user_missing_token(monkeypatch, authorization):
    post = edl_response(monkeypatch, 200, {"uid": "edl_user"})
    with pytest.raises(authenticator.OAuthError):
        EDLAuthProvider.get_user(authorization)
    post.assert_not_called()

def test_get_user_without_uid(monkeypatch):
    edl_response(monkeypatch, 200, {"first_name": "No", "last_name": "Uid"})
    with pytest.raises(RuntimeError):
        EDLAuthProvider.get_user("Bearer edl-access-token")

def test_get_user_edl_unavailable(monkeypatch):
    edl_response(monkeypatch, 500, "Internal Server Error")
    with pytest.raises(requests.HTTPError):
        EDLAuthProvider.get_user("Bearer edl-access-token")

# the provider plugs into the shared handlers
def test_login_redirects_to_edl(monkeypatch):
    monkeypatch.setattr(authenticator, "TRUSTED_REDIRECT_HOSTS", {"slideruleearth.io"})
    monkeypatch.setattr(authenticator, "create_signed_state", lambda payload: f"signed:{payload}")
    rsps = authenticator.handle_basic_login({"queryStringParameters": {"redirect_uri": "https://client.slideruleearth.io/"}}, EDLAuthProvider())
    assert rsps["headers"]["Location"].startswith("https://urs.earthdata.nasa.gov/oauth/authorize?")
    assert rsps["headers"]["Set-Cookie"].startswith(f"{authenticator.LOGIN_BINDING_COOKIE}=")
