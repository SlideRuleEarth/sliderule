"""
Helpers for the authenticator tests: request builders, PKCE helpers, and a fake GitHub
(answers the GitHub endpoints the authenticator calls, so no stub server is needed)
"""

import base64
import hashlib
import json
import os
import urllib.parse

# #######################
# Request Helpers
# #######################

def generate_code_verifier() -> str:
    """
    Generate a cryptographically random code_verifier.

    OAuth 2.1 / RFC 7636 requirements:
      - 43-128 characters
      - Characters from: A-Z a-z 0-9 - . _ ~  (unreserved URI chars)

    Using 32 random bytes → 43-char base64url string (no padding), which
    sits comfortably in the middle of the allowed range.
    """
    return base64.urlsafe_b64encode(os.urandom(32)).rstrip(b'=').decode()

def generate_code_challenge(code_verifier: str) -> str:
    """
    Derive the code_challenge from the verifier using S256.

    S256 is required by OAuth 2.1 (plain is deprecated).
    code_challenge = BASE64URL(SHA-256(ASCII(code_verifier)))
    """
    digest = hashlib.sha256(code_verifier.encode('ascii')).digest()
    return base64.urlsafe_b64encode(digest).rstrip(b'=').decode()

def build_query_request(path, query=None):
    return {
        "rawPath": path,
        "queryStringParameters": query if query is not None else {}
    }

def build_body_request(path, body=None):
    return {
        "rawPath": path,
        "body": json.dumps(body) if body is not None else ''
    }

def build_form_request(path, body=None):
    return {
        "rawPath": path,
        "requestContext": {"http": {"method": "POST"}},
        "body": urllib.parse.urlencode(body) if body is not None else ''
    }

def check_dictionary(superset, subset):
    status = True
    for x,y in subset.items():
        if superset[x].strip() != y.strip():
            print(f"Mismatch in {x}: {y} != {superset[x]}")
            status = False
            break
    return status

# #######################
# Fake GitHub
# #######################

class FakeResponse:
    """
    The parts of a requests.Response the authenticator uses
    """
    def __init__(self, status_code, body):
        self.status_code = status_code
        self.body = body
        self.text = json.dumps(body)
    def json(self):
        return self.body

class FakeGitHub:
    """
    Stands in for requests.post and requests.get, answering by url the way GitHub would;
    set login to choose which GitHub account logs in
    """
    def __init__(self, github_oauth):
        self.github_oauth = github_oauth # module, read at call time so tests can change its urls
        self.login = "my-user-name"
        self.requests = [] # (method, url, data) of every call, for tests to inspect

    def post(self, url, headers=None, data=None, timeout=None, **kwargs):
        self.requests.append(("POST", url, data))
        if url == self.github_oauth.GITHUB_TOKEN_URL:
            return FakeResponse(200, {"received": data, "access_token": "stubbed-token"})
        raise AssertionError(f"unexpected POST to {url}")

    def get(self, url, headers=None, timeout=None, **kwargs):
        self.requests.append(("GET", url, None))
        if url == f"{self.github_oauth.GITHUB_API_URL}/user":
            return FakeResponse(200, {"login": self.login})
        raise AssertionError(f"unexpected GET of {url}")
