from main import lambda_gateway
from oauth_helpers import *
from datetime import datetime
import json
import pytest

pytestmark = pytest.mark.usefixtures("fake_github") # GitHub is faked by the fake_github fixture in conftest.py

# #######################
# Globals
# #######################

parms = {
    "redirect_uris": ["https://localhost/myapp"],
    "client_name": 'Unknown Client',
    "grant_types": ['authorization_code'],
    "response_types": ['code'],
    "auth_method": 'none',
    "challenge_method": 'S256',
    "scope": 'sliderule:access'
}

# #######################
# Test Functions
# #######################

#
# Test Nominal
#
def test_nominal():
    rqst = build_body_request('/auth/github/register', parms)
    rsps = lambda_gateway(rqst, None)
    assert rsps['statusCode'] == 201
    assert check_dictionary(rsps['headers'], {
        'Content-Type': 'application/json',
        'Cache-Control': 'no-store'
    })
    body = json.loads(rsps['body'])
    scopes = body["scope"].split()
    assert len(body["client_id"]) > 0
    assert int(body["client_id_issued_at"]) <= int(datetime.now().timestamp())
    assert body["client_name"] == "Unknown Client"
    assert len(body["redirect_uris"]) == 1
    assert body["redirect_uris"][0] == "https://localhost/myapp"
    assert len(body["grant_types"]) == 1
    assert body["grant_types"][0] == "authorization_code"
    assert len(body["response_types"]) == 1
    assert body["response_types"][0] == "code"
    assert body["token_endpoint_auth_method"] == "none"
    assert body["code_challenge_method"] == "S256"
    assert len(scopes) == 1
    assert scopes[0] == "sliderule:access"

#
# Test Invalid Redirect
#
def test_invalid_redirect():
    # invalid type
    rqst = build_body_request('/auth/github/register', parms | {"redirect_uris": {}})
    rsps = lambda_gateway(rqst, None)
    assert rsps['statusCode'] == 400
    # empty
    rqst = build_body_request('/auth/github/register', parms | {"redirect_uris": []})
    rsps = lambda_gateway(rqst, None)
    assert rsps['statusCode'] == 400
    # invalid entry - not https
    rqst = build_body_request('/auth/github/register', parms | {"redirect_uris": ["http://mydomain.com"]})
    rsps = lambda_gateway(rqst, None)
    assert rsps['statusCode'] == 400
    # invalid entry - type
    rqst = build_body_request('/auth/github/register', parms | {"redirect_uris": [1234]})
    rsps = lambda_gateway(rqst, None)
    assert rsps['statusCode'] == 400

#
# Test Invalid Client Name
#
def test_invalid_client_name():
    # invalid type
    rqst = build_body_request('/auth/github/register', parms | {"client_name": {}})
    rsps = lambda_gateway(rqst, None)
    assert rsps['statusCode'] == 400
    # too long
    rqst = build_body_request('/auth/github/register', parms | {"client_name": "long"*100})
    rsps = lambda_gateway(rqst, None)
    assert rsps['statusCode'] == 400

#
# Test Invalid Grant Types
#
def test_invalid_grant_types():
    # invalid type
    rqst = build_body_request('/auth/github/register', parms | {"grant_types": {}})
    rsps = lambda_gateway(rqst, None)
    assert rsps['statusCode'] == 400
    # not allowed
    rqst = build_body_request('/auth/github/register', parms | {"grant_types": "my grant"})
    rsps = lambda_gateway(rqst, None)
    assert rsps['statusCode'] == 400

#
# Test Invalid Response Types
#
def test_invalid_response_types():
    # invalid type
    rqst = build_body_request('/auth/github/register', parms | {"response_types": {}})
    rsps = lambda_gateway(rqst, None)
    assert rsps['statusCode'] == 400
    # not allowed
    rqst = build_body_request('/auth/github/register', parms | {"response_types": "my response"})
    rsps = lambda_gateway(rqst, None)
    assert rsps['statusCode'] == 400

#
# Test Invalid Auth Method
#
def test_invalid_auth_method():
    # not allowed
    rqst = build_body_request('/auth/github/register', parms | {"token_endpoint_auth_method": "my auth"})
    rsps = lambda_gateway(rqst, None)
    assert rsps['statusCode'] == 400

#
# Test Invalid Challenge Method
#
def test_invalid_challenge_method():
    # not allowed
    rqst = build_body_request('/auth/github/register', parms | {"code_challenge_method": "my challenge"})
    rsps = lambda_gateway(rqst, None)
    assert rsps['statusCode'] == 400

#
# Test Invalid Scope
#
def test_invalid_scope():
    # invalid type
    rqst = build_body_request('/auth/github/register', parms | {"scope": 5})
    rsps = lambda_gateway(rqst, None)
    assert rsps['statusCode'] == 400
