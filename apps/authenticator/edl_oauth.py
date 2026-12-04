import os
import urllib.parse
import requests
import authenticator

# =============================================================================
# Earth Data Login Globals
# =============================================================================

EDL_CLIENT_SECRET_NAME = os.environ['EDL_CLIENT_SECRET_NAME'] # Secrets Manager JSON: {"id": <application client id>, "secret": <application password>}
EDL_URL = os.environ.get('EDL_URL', 'https://urs.earthdata.nasa.gov') # https://uat.urs.earthdata.nasa.gov for the UAT environment

# =============================================================================
# Earth Data Login Authentication Provider
# =============================================================================

class EDLAuthProvider(authenticator.AuthProvider):

    @staticmethod
    def redirect_uri() -> str:
        """
        Callback registered with the EDL application; the authorize and token requests must both send it
        """
        return f"https://{authenticator.AUTHENTICATOR_HOSTNAME}/auth/edl/callback"

    @staticmethod
    def get_user(authorization_str: str) -> str:
        """
        Get the EDL username (uid) that a token belongs to.
        authorization_str is "<scheme> <token>", e.g. "Bearer <token>"
        """
        # pull the token out of the authorization string
        _, _, token = authorization_str.partition(' ')
        if not token.strip():
            raise authenticator.OAuthError(401, "invalid_token", "missing token")

        # look up the user the token was issued to; EDL also checks the token was issued for this application
        response = requests.post(
            f"{EDL_URL}/oauth/tokens/user",
            headers={
                'Accept': 'application/json',
                'Content-Type': 'application/x-www-form-urlencoded'
            },
            data={
                'token': token.strip(),
                'client_id': authenticator.get_secret(EDL_CLIENT_SECRET_NAME)["id"]
            },
            timeout=authenticator.HTTP_TIMEOUT_SECONDS
        )

        # EDL rejecting the token (expired, revoked, or issued to another application) is the caller's mistake;
        # any other failure is EDL's, which main reports as an upstream error
        if response.status_code in (401, 403):
            raise authenticator.OAuthError(401, "invalid_token", "Earthdata Login did not accept the token")
        if response.status_code != 200:
            raise requests.HTTPError(f"Failed to get user info: {response.status_code} {response.text}", response=response)

        username = response.json().get("uid")
        if not username:
            raise RuntimeError(f'Could not get EDL username: {response.text}')

        return f"edl:{username}"

    @staticmethod
    def get_auth_url(host_state: str) -> dict:
        # Build authorization URL (step 2 of the EDL SSO flow)
        auth_parms = {
            'client_id': authenticator.get_secret(EDL_CLIENT_SECRET_NAME)["id"],
            'response_type': 'code',
            'redirect_uri': EDLAuthProvider.redirect_uri(),
            'state': host_state
        }
        auth_url = f"{EDL_URL}/oauth/authorize?{urllib.parse.urlencode(auth_parms)}"
        # Return response
        return authenticator.json_response(302, None, headers={
            'Location': auth_url,
            'Cache-Control': 'no-cache, no-store, must-revalidate'
        })

    @staticmethod
    def exchange_code_for_token(code: str) -> str:
        """
        Exchange authorization code for access token (step 8 of the EDL SSO flow);
        the application authenticates with HTTP Basic using its client id and password
        """
        response = requests.post(
            f"{EDL_URL}/oauth/token",
            auth=(authenticator.get_secret(EDL_CLIENT_SECRET_NAME)["id"], authenticator.get_secret(EDL_CLIENT_SECRET_NAME)["secret"]),
            headers={
                'Accept': 'application/json',
                'Content-Type': 'application/x-www-form-urlencoded'
            },
            data={
                'grant_type': 'authorization_code',
                'code': code,
                'redirect_uri': EDLAuthProvider.redirect_uri()
            },
            timeout=authenticator.HTTP_TIMEOUT_SECONDS
        )

        # parse response (EDL answers bad application credentials with plain text, not JSON)
        try:
            data = response.json()
        except ValueError:
            data = {}

        # an invalid or expired code is the client's mistake; any other error is a problem
        # with this app's configuration (credentials, redirect uri), not the client's request
        if data.get('error') in ('invalid_code', 'invalid_grant'): # EDL reports a bad code as invalid_code; invalid_grant is the OAuth standard
            raise authenticator.OAuthError(400, "invalid_grant", "authorization code is invalid or expired")
        if response.status_code >= 500:
            raise requests.HTTPError(f"Failed to exchange code for token: {response.status_code} {response.text}", response=response)
        if response.status_code != 200:
            raise RuntimeError(f"Failed to exchange code for token: {response.status_code} {response.text}")

        access_token = data.get('access_token')
        if not access_token:
            raise RuntimeError("No access token in response")

        return access_token
