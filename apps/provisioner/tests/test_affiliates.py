from provisioner import lambda_gateway

AFFILIATE = "github:affiliate-user"

#
# Test Max TTL
#
def test_max_ttl():
    rsps = lambda_gateway({
        "requestContext": {
            "authorizer": {
                "jwt": {
                    "claims": {
                        "org_roles": '[affiliate]',
                        "sub": AFFILIATE,
                        "aud": '[test]',
                    }
                }
            }
        },
        "rawPath": "/info",
        "body": '{"cluster":"test","node_capacity":"1","ttl":"1000"}'
    }, None)
    assert rsps['statusCode'] == 403

#
# Test Max Node
#
def test_max_node():
    rsps = lambda_gateway({
        "requestContext": {
            "authorizer": {
                "jwt": {
                    "claims": {
                        "org_roles": '[affiliate]',
                        "sub": AFFILIATE,
                        "aud": '[test]',
                    }
                }
            }
        },
        "rawPath": "/info",
        "body": '{"cluster":"test","node_capacity":"100","ttl":"15"}'
    }, None)
    assert rsps['statusCode'] == 403

#
# Test Invalid Cluster
#
def test_invalid_cluster():
    rsps = lambda_gateway({
        "requestContext": {
            "authorizer": {
                "jwt": {
                    "claims": {
                        "org_roles": '[affiliate]',
                        "sub": AFFILIATE,
                        "aud": '[test]',
                    }
                }
            }
        },
        "rawPath": "/info",
        "body": '{"cluster":"myowncluster","node_capacity":"1","ttl":"15"}'
    }, None)
    assert rsps['statusCode'] == 403
