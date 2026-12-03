import base64
import json
import os
import urllib.parse
import requests
import authenticator

# =============================================================================
# GitHub Globals
# =============================================================================

GITHUB_CLIENT_SECRET_NAME = os.environ.get('GITHUB_CLIENT_SECRET_NAME')
GITHUB_AUTHORIZE_URL = os.environ.get('GITHUB_AUTHORIZE_URL','https://github.com/login/oauth/authorize')
GITHUB_TOKEN_URL = os.environ.get('GITHUB_TOKEN_URL','https://github.com/login/oauth/access_token')
GITHUB_DEVICE_CODE_URL = os.environ.get('GITHUB_DEVICE_CODE_URL','https://github.com/login/device/code')
GITHUB_API_URL = os.environ.get('GITHUB_API_URL','https://api.github.com')

# =============================================================================
# GitHub Authentication Provider
# =============================================================================

class GitHubAuthProvider(authenticator.AuthProvider):

    @staticmethod
    def get_user(authorization_str: str) -> str:
        """Get authenticated user's GitHub profile."""
        response = requests.get(
            f"{GITHUB_API_URL}/user",
            headers={
                'Authorization': authorization_str,
                'Accept': 'application/vnd.github.v3+json'
            },
            timeout=authenticator.HTTP_TIMEOUT_SECONDS
        )

        if response.status_code != 200:
            raise Exception(f"Failed to get user info: {response.text}")

        github_account = response.json()
        username = github_account.get("login")
        if not username:
            raise RuntimeError('Could not get GitHub username')

        return username

    @staticmethod
    def get_auth_url(host_state: str) -> dict:
        # Build authorization URL
        auth_parms = {
            'client_id': authenticator.get_secret(GITHUB_CLIENT_SECRET_NAME)["id"],
            'redirect_uri': f"https://{authenticator.AUTHENTICATOR_HOSTNAME}/auth/github/callback",
            'scope': 'read:org',
            'state': host_state
        }
        auth_url = f"{GITHUB_AUTHORIZE_URL}?{urllib.parse.urlencode(auth_parms)}"
        # Return response
        return authenticator.json_response(302, None, headers={
            'Location': auth_url,
            'Cache-Control': 'no-cache, no-store, must-revalidate'
        })

    @staticmethod
    def exchange_code_for_token(code: str) -> str:
        """
        Exchange authorization code for access token.
        Using the host header field from the request as an added level of verification:
        we check the host is allowed, and GitHub checks that it matches the original request.
        The host header in this case does not get used for anything other than being checked.
        """
        response = requests.post(
            GITHUB_TOKEN_URL,
            headers={
                'Accept': 'application/json',
                'Content-Type': 'application/x-www-form-urlencoded'
            },
            data={
                'client_id': authenticator.get_secret(GITHUB_CLIENT_SECRET_NAME)["id"],
                'client_secret': authenticator.get_secret(GITHUB_CLIENT_SECRET_NAME)["secret"],
                'code': code,
                'redirect_uri': f"https://{authenticator.AUTHENTICATOR_HOSTNAME}/auth/github/callback"
            },
            timeout=authenticator.HTTP_TIMEOUT_SECONDS
        )

        if response.status_code != 200:
            raise RuntimeError(f"Failed to exchange code for token: {response.text}")

        data = response.json()

        # GitHub reports an invalid or expired code as bad_verification_code;
        # any other error is a problem with this app's configuration, not the client's request
        if data.get('error') == 'bad_verification_code':
            raise authenticator.OAuthError(400, "invalid_grant", "authorization code is invalid or expired")
        if 'error' in data:
            raise RuntimeError(f"GitHub OAuth error: {data.get('error_description', data['error'])}")

        access_token = data.get('access_token')
        if not access_token:
            raise RuntimeError("No access token in response")

        return access_token

    @staticmethod
    def handle_device_code_request(event):
        """
        Handle Device Flow initiation.
        Returns device_code, user_code, and verification_uri for the user.

        POST /auth/github/device
        """
        # Request device code from GitHub
        response = requests.post(
            GITHUB_DEVICE_CODE_URL,
            headers={
                'Accept': 'application/json',
                'Content-Type': 'application/x-www-form-urlencoded'
            },
            data={
                'client_id': authenticator.get_secret(GITHUB_CLIENT_SECRET_NAME)["id"],
                'scope': 'read:org'
            },
            timeout=authenticator.HTTP_TIMEOUT_SECONDS
        )

        if response.status_code != 200:
            print(f"GitHub device code request failed: {response.status_code} {response.text}")
            return authenticator.json_response(500, {
                'error': 'device_code_request_failed',
                'error_description': f"GitHub returned status {response.status_code}"
            })

        data = response.json()
        if 'error' in data:
            return authenticator.json_response(400, {
                'error': data.get('error'),
                'error_description': data.get('error_description', 'Unknown error')
            })

        # Return the device code info to the client
        return authenticator.json_response(200, {
            'device_code': data.get('device_code'),
            'user_code': data.get('user_code'),
            'verification_uri': data.get('verification_uri'),
            'verification_uri_complete': data.get('verification_uri_complete'),
            'expires_in': data.get('expires_in'),
            'interval': data.get('interval', 5)
        })

    @staticmethod
    def handle_device_poll(event):
        """
        Handle Device Flow polling.
        Client polls this endpoint with device_code to check if user has authorized.

        POST /auth/github/device/poll
        Body: { "device_code": "..." }

        Returns:
        - 200 with membership info if authorized
        - 202 with authorization_pending if user hasn't authorized yet
        - 400 with error if authorization failed or expired
        """
        # Get request body
        body = event.get('body', '{}')
        if event.get('isBase64Encoded', False):
            body = base64.b64decode(body).decode('utf-8')

        # Parse request body
        try:
            # Try JSON-encoded format
            parms = json.loads(body) if body else {}
        except json.JSONDecodeError:
            # Try URL-encoded format
            parms = dict(urllib.parse.parse_qsl(body))

        # Retrieve device code
        device_code = parms.get('device_code')
        if not device_code:
            raise authenticator.OAuthError(400, 'missing_device_code', 'device_code is required')

        # Poll GitHub for access token
        data = requests.post(
            GITHUB_TOKEN_URL,
            headers={
                'Accept': 'application/json',
                'Content-Type': 'application/x-www-form-urlencoded'
            },
            data={
                'client_id': authenticator.get_secret(GITHUB_CLIENT_SECRET_NAME)["id"],
                'client_secret': authenticator.get_secret(GITHUB_CLIENT_SECRET_NAME)["secret"],
                'device_code': device_code,
                'grant_type': 'urn:ietf:params:oauth:grant-type:device_code'
            },
            timeout=authenticator.HTTP_TIMEOUT_SECONDS
        ).json()

        # Handle errors (not all are fatal)
        if 'error' in data:
            error = data.get('error')

            # authorization_pending means user hasn't authorized yet - keep polling
            if error == 'authorization_pending':
                return authenticator.json_response(202, {
                    'status': 'pending',
                    'error': error,
                    'error_description': data.get('error_description', 'Waiting for user authorization')
                })

            # slow_down means client is polling too fast
            if error == 'slow_down':
                return authenticator.json_response(202, {
                    'status': 'pending',
                    'error': error,
                    'error_description': data.get('error_description', 'Polling too fast'),
                    'interval': data.get('interval', 10)
                })

            # Other errors are terminal
            return authenticator.json_response(400, {
                'status': 'error',
                'error': error,
                'error_description': data.get('error_description', 'Authorization failed')
            })

        # Authenticate user to get token and metadata (device flow supports all scopes)
        access_token = data['access_token'] # throws unhandled exception if not present
        username = GitHubAuthProvider.get_user(f'Bearer {access_token}')
        scope = parms.get('scope', ' '.join(authenticator.ALLOWED_SCOPES["developer"])).split()
        token, metadata = authenticator.authorize_user(username, scope, ["guest", "affiliate", "member", "developer"])

        # Response with a successful authentication
        return authenticator.json_response(200, {
            "status": "success",
            "token": token,
            "metadata": metadata
        }, headers={
            "Cache-Control": "no-store" # never cache token responses (RFC 6749 5.1)
        })