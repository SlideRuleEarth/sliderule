from main import lambda_gateway
from authenticator import create_signed_state
from oauth_helpers import *
from urllib.parse import urlparse, parse_qsl
import json
import base64
import uuid
import pytest

pytestmark = pytest.mark.usefixtures("fake_github") # GitHub is faked by the fake_github fixture in conftest.py

# #######################
# Globals
# #######################

redirect_uri = "https://localhost/myapp"

register_rqst = build_body_request('/auth/github/register', {
    "redirect_uris": [redirect_uri],
    "client_name": 'Unknown Client',
    "grant_types": ['authorization_code'],
    "response_types": ['code'],
    "auth_method": 'none',
    "challenge_method": 'S256',
    "scope": 'sliderule:access'
})

register_rsps = json.loads(lambda_gateway(register_rqst, None)["body"])

code_verifier = generate_code_verifier()
code_challenge = generate_code_challenge(code_verifier)

state = "of-the-union"

def login():

    global register_rsps, redirect_uri, state, code_challenge

    login_rqst = build_query_request('/auth/github/login', {
        "response_type":            "code",
        "client_id":                register_rsps["client_id"],
        "redirect_uri":             redirect_uri,
        "state":                    state,
        "scope":                    "sliderule:access",
        "code_challenge":           code_challenge,
        "code_challenge_method":    'S256'
    })

    login_rsps = lambda_gateway(login_rqst, None)

    login_parms = dict(parse_qsl(urlparse(login_rsps['headers']['Location']).query))

    parms = {
        "code": "super-secret-code",
        "state": login_parms['state']
    }

    return parms

# #######################
# Test Functions
# #######################

#
# Test Nominal
#
def test_nominal():
    rqst = build_query_request('/auth/github/callback', login())
    rsps = lambda_gateway(rqst, None)
    redirect_parms = dict(parse_qsl(urlparse(rsps['headers']['Location']).query))
    assert rsps['statusCode'] == 302
    assert check_dictionary(rsps['headers'], {
        'Content-Type': 'application/json',
        'Cache-Control': 'no-cache, no-store, must-revalidate'
    })
    assert redirect_uri in rsps['headers']['Location']
    assert 'code' in redirect_parms
    assert len(redirect_parms['code']) > 0
    assert redirect_parms['state'] == state

#
# Test Invalid State
#
def test_invalid_state():
    rqst = build_query_request('/auth/github/callback', login() | {"state": "bogus"})
    rsps = lambda_gateway(rqst, None)
    assert rsps['statusCode'] == 400

#
# Test Invalid Session
#
def test_invalid_session():
    client_id = "bogus"
    redirect_uri_b64 = base64.urlsafe_b64encode(redirect_uri.encode()).decode()
    github_state = create_signed_state(f"{client_id}:{uuid.uuid4()}:{redirect_uri_b64}:{state}")
    session = login()
    rqst = build_query_request('/auth/github/callback', session | {"state": github_state})
    rsps = lambda_gateway(rqst, None)
    assert rsps['statusCode'] == 302

#
# Test Invalid Redirect
#
def test_invalid_redirect():
    bad_redirect = "bogus"
    redirect_uri_b64 = base64.urlsafe_b64encode(bad_redirect.encode()).decode()
    github_state = create_signed_state(f"{register_rsps["client_id"]}:{uuid.uuid4()}:{redirect_uri_b64}:{state}")
    session = login()
    rqst = build_query_request('/auth/github/callback', session | {"state": github_state})
    rsps = lambda_gateway(rqst, None)
    assert rsps['statusCode'] == 400

#
# Test GitHub Error
#
def test_github_error():
    session = login()
    rqst = build_query_request('/auth/github/callback', session | {"error": "it happens sometimes"})
    rsps = lambda_gateway(rqst, None)
    redirect_parms = dict(parse_qsl(urlparse(rsps['headers']['Location']).query))
    assert rsps['statusCode'] == 302
    assert 'error' in redirect_parms
    assert 'code' not in redirect_parms
    assert 'state' in redirect_parms

#
# Test Missing Code
#
def test_missing_code():
    session = login()
    rqst = build_query_request('/auth/github/callback', {"state": session['state']})
    rsps = lambda_gateway(rqst, None)
    redirect_parms = dict(parse_qsl(urlparse(rsps['headers']['Location']).query))
    assert rsps['statusCode'] == 302
    assert 'error' in redirect_parms
    assert 'code' not in redirect_parms
    assert 'state' in redirect_parms
