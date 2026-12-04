from provisioner import lambda_gateway
from datetime import datetime, timezone
from cryptography.hazmat.primitives.serialization import load_ssh_private_key
from cryptography.hazmat.primitives.asymmetric.ed25519 import Ed25519PrivateKey
import base64

# #######################
# Helper Functions
# #######################

def sign(private_key, path, body=""):
    """
    Returns the signature headers for a request, built the way the SlideRule client builds them
    """
    timestamp = str(int(datetime.now(timezone.utc).timestamp()))
    path_b64 = base64.urlsafe_b64encode(path.encode()).decode()
    body_b64 = base64.urlsafe_b64encode(body.encode()).decode()
    signature = private_key.sign(f"{path_b64}:{timestamp}:{body_b64}".encode("utf-8"))
    return {"x-sliderule-timestamp": timestamp, "x-sliderule-signature": base64.b64encode(signature).decode("ascii")}

def info_request(username, signature_headers):
    return lambda_gateway({
        "requestContext": {
            "authorizer": {
                "jwt": {
                    "claims": {
                        "org_roles": "[member developer]",
                        "aud": "[*]",
                        "sub": username
                    }
                }
            }
        },
        "headers": {"host": "slideruleearth.io"} | signature_headers,
        "rawPath": "/info",
        "body": ""
    }, None)

# #######################
# Test Functions
# #######################

#
# Test Key Signing
#
def test_key_signing(developer, signing_key):
    private_key = load_ssh_private_key(signing_key, password=None)
    rsps = info_request(developer, sign(private_key, "slideruleearth.io/info"))
    assert rsps['statusCode'] == 200

#
# Test Key Signing from SlideRule Client
#
def test_sliderule_key_signing(developer, sliderule_home):
    import sliderule
    session = sliderule.create_session(domain="slideruleearth.io", cluster=None) # no cluster, so no login
    headers = {}
    session._Session__signrequest(headers, "slideruleearth.io/info", "") # signs with ~/.sliderule_key
    rsps = info_request(developer, {k: headers[k] for k in ["x-sliderule-timestamp", "x-sliderule-signature"]})
    assert rsps['statusCode'] == 200

#
# Test Signature from Another Key
#
def test_wrong_key_rejected(developer):
    rsps = info_request(developer, sign(Ed25519PrivateKey.generate(), "slideruleearth.io/info"))
    assert rsps['statusCode'] == 403

#
# Test Developer without a Registered Key
#
def test_unknown_developer_rejected(signing_key):
    private_key = load_ssh_private_key(signing_key, password=None)
    rsps = info_request("github:unregistered-developer", sign(private_key, "slideruleearth.io/info"))
    assert rsps['statusCode'] == 403
