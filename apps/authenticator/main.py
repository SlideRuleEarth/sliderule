import traceback
import requests
import github_oauth
from github_oauth import GitHubAuthProvider
from authenticator import *

def lambda_gateway(event, context):
    """
    Main Lambda handler - routes requests based on path.
    """
    path = event.get('rawPath', '')
    method = event.get('requestContext', {}).get('http', {}).get('method', 'GET')
    print(f"Received request: {method} {path}")

    try:
        # Web OAuth2.1 Flow
        if path == '/auth/github/register':
            return handle_register(event)
        elif path == '/auth/github/login':
            return handle_login(event, GitHubAuthProvider())
        elif path == '/auth/github/callback':
            return handle_callback(event,GitHubAuthProvider())
        elif path == '/auth/github/token':
            return handle_token(event, GitHubAuthProvider())

        # Web Basic Flow
        elif path == '/auth/github/basic/login':
            return handle_basic_login(event, GitHubAuthProvider())

        # PAT Key Flow
        elif path == '/auth/github/pat':
            return handle_pat_login(event, GitHubAuthProvider())

        # Device Flow (for CLI/Python Clients)
        elif path == '/auth/github/device':
            return github_oauth.handle_device_code_request(event)
        elif path == '/auth/github/device/poll':
            return github_oauth.handle_device_poll(event)

        # Refresh token (for CLI/Python Clients)
        elif path == '/auth/refresh':
            return handle_refresh(event)
        # Public key endpoint for JWT verification (PEM)
        elif path == '/auth/pem':
            return handle_pem(event)

        # Public key endpoint for JWT verification (JWKS)
        elif path == '/.well-known/jwks.json':
            return handle_jwks(event)
        # OpenID Configuration Discovery
        elif path == '/.well-known/openid-configuration':
            return handle_openid(event)
        # OAuth 2.1 Service Metadata
        elif path == '/.well-known/oauth-authorization-server':
            return handle_authorization_server(event)

        # Unknown path
        else:
            return json_response(404, {
                'error': 'Not found'
            })

    # Upstream Errors (checked before ValueError since requests' JSONDecodeError subclasses it)
    except requests.exceptions.RequestException as e:
        traceback.print_exc()
        return json_response(502, {
            'error': 'upstream_error',
            'error_description': 'error communicating with upstream service'
        })

    # Parameter Errors
    except ValueError as e:
        traceback.print_exc()
        return json_response(400, {
            'error': 'invalid_request',
            'error_description': f'request contained invalid parameters'
        })

    # OAuth Errors
    except OAuthError as e:
        traceback.print_exc()
        return e.response()

    # Redirect Errors
    except RedirectError as e:
        traceback.print_exc()
        return e.response()

    # Unhandled Errors
    except Exception as e:
        traceback.print_exc()
        return json_response(500, {
            'error': 'internal_error',
            'error_description': 'unhandled exception'
        })
