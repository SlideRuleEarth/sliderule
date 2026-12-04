import traceback
import requests
import authenticator
from github_oauth import GitHubAuthProvider
from edl_oauth import EDLAuthProvider

AUTH_PROVIDERS = {
    "github": GitHubAuthProvider(),
    "edl": EDLAuthProvider()
}

def lambda_gateway(event, context):
    """
    Main Lambda handler - routes requests based on path.
    """
    path = event.get('rawPath', '')
    method = event.get('requestContext', {}).get('http', {}).get('method', 'GET')
    print(f"Received request: {method} {path}")

    try:
        # Web OAuth2.1 Flow
        if path == '/auth/register':
            return authenticator.handle_register(event)
        elif path == '/auth/login':
            return authenticator.handle_login(event, AUTH_PROVIDERS)
        elif path == '/auth/token':
            return authenticator.handle_token(event, AUTH_PROVIDERS)
        elif path == '/auth/github/callback':
            return authenticator.handle_callback(event, AUTH_PROVIDERS['github'])
        elif path == '/auth/edl/callback':
            return authenticator.handle_callback(event, AUTH_PROVIDERS['edl'])

        # Web Basic Flow
        elif path == '/auth/github/basic/login':
            return authenticator.handle_basic_login(event, AUTH_PROVIDERS['github'])
        elif path == '/auth/edl/basic/login':
            return authenticator.handle_basic_login(event, AUTH_PROVIDERS['edl'])

        # PAT Key Flow
        elif path == '/auth/github/pat':
            return authenticator.handle_pat_login(event, AUTH_PROVIDERS['github'])
        elif path == '/auth/edl/pat':
            return authenticator.handle_pat_login(event, AUTH_PROVIDERS['edl'])

        # GitHub Device Flow (for CLI/Python Clients)
        elif path == '/auth/github/device':
            return GitHubAuthProvider.handle_device_code_request(event)
        elif path == '/auth/github/device/poll':
            return GitHubAuthProvider.handle_device_poll(event)

        # Refresh token (for CLI/Python Clients)
        elif path == '/auth/refresh':
            return authenticator.handle_refresh(event)
        # Public key endpoint for JWT verification (PEM)
        elif path == '/auth/pem':
            return authenticator.handle_pem(event)

        # Public key endpoint for JWT verification (JWKS)
        elif path == '/.well-known/jwks.json':
            return authenticator.handle_jwks(event)
        # OpenID Configuration Discovery
        elif path == '/.well-known/openid-configuration':
            return authenticator.handle_openid(event)
        # OAuth 2.1 Service Metadata
        elif path == '/.well-known/oauth-authorization-server':
            return authenticator.handle_authorization_server(event)

        # Unknown path
        else:
            return authenticator.json_response(404, {
                'error': 'Not found'
            })

    # Upstream Errors (checked before ValueError since requests' JSONDecodeError subclasses it)
    except requests.exceptions.RequestException:
        traceback.print_exc()
        return authenticator.json_response(502, {
            'error': 'upstream_error',
            'error_description': 'error communicating with upstream service'
        })

    # Parameter Errors
    except ValueError:
        traceback.print_exc()
        return authenticator.json_response(400, {
            'error': 'invalid_request',
            'error_description': f'request contained invalid parameters'
        })

    # OAuth Errors
    except authenticator.OAuthError as e:
        traceback.print_exc()
        return e.response()

    # Redirect Errors
    except authenticator.RedirectError as e:
        traceback.print_exc()
        return e.response()

    # Unhandled Errors
    except Exception:
        traceback.print_exc()
        return authenticator.json_response(500, {
            'error': 'internal_error',
            'error_description': 'unhandled exception'
        })
