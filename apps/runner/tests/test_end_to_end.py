from runner import lambda_gateway
import sliderule
import json
import pytest

# #######################
# Fixtures
# #######################

@pytest.fixture
def session(sliderule_home):
    """
    SlideRule client session that signs with the member's key (no cluster, so no login)
    """
    return sliderule.create_session(domain="slideruleearth.io", cluster=None)

# #######################
# Helper Functions
# #######################

def signed_request(session, username, org_roles, path, body):
    headers = {}
    session._Session__signrequest(headers, f"slideruleearth.io{path}", body)
    return lambda_gateway({
        "requestContext": {
            "authorizer": {
                "jwt": {
                    "claims": {
                        "org_roles": org_roles,
                        "sub": username
                    }
                }
            }
        },
        "headers": {
            "host": "slideruleearth.io",
            "x-sliderule-timestamp": headers["x-sliderule-timestamp"],
            "x-sliderule-signature": headers["x-sliderule-signature"]
        },
        "rawPath": path,
        "body": body
    }, None)

# #######################
# Test Functions
# #######################

#
# Test Key Signing
#
def test_key_signing(session, member):
    body = json.dumps({"job_state": ["SUBMITTED"], "job_id": "does_not_exist"})
    rsps = signed_request(session, member, "[member]", "/report/queue", body)
    assert rsps['statusCode'] == 200

#
# Test Unregistered User
#
def test_unregistered_user(session):
    body = json.dumps({"job_state": ["SUBMITTED"], "job_id": "does_not_exist"})
    rsps = signed_request(session, "github:unregistered-user", "[member]", "/report/queue", body)
    assert rsps['statusCode'] == 403

#
# Test Membership
#
def test_not_member(session, member):
    body = json.dumps({"job_state": ["SUBMITTED"]})
    rsps = signed_request(session, member, "[]", "/report/queue", body)
    assert rsps['statusCode'] == 400

#
# Test Path
#
def test_invalid_path(session, member):
    rsps = signed_request(session, member, "[member]", "/does-not-exist", "")
    assert rsps['statusCode'] == 404
