"""
Offline tests for validate_request; needs no AWS resources:
    pixi run pytest tests/test_request_validation.py
"""

import os
import json
from unittest import mock
import pytest

os.environ.setdefault("AWS_DEFAULT_REGION", "us-east-1")
with mock.patch("boto3.client"), mock.patch("boto3.resource"):
    import provisioner

# #######################
# Globals
# #######################

PUBLIC_CLUSTER_NAME = "sliderule-20261201120000"

MEMBER = {
    "username": "github:alice",
    "orgRoles": ["member"],
    "deployableClusters": ["alice", PUBLIC_CLUSTER_NAME], # tokens issued before the sliderule audience carry the public cluster
    "maxNodes": 10,
    "maxTTL": 720
}

DEVELOPER = MEMBER | {"orgRoles": ["member", "developer"], "deployableClusters": ["*"]}

# #######################
# Fixtures
# #######################

@pytest.fixture(autouse=True)
def public_cluster(monkeypatch):
    monkeypatch.setattr(provisioner, "PUBLIC_CLUSTER", "sliderule")
    monkeypatch.setattr(provisioner, "DOMAIN", "slideruleearth.io")
    monkeypatch.setattr(provisioner, "verify_signature", lambda *args: True)
    monkeypatch.setattr(provisioner.socket, "gethostbyname", lambda host: "10.0.0.1")
    monkeypatch.setattr(provisioner, "get_instance_by_ip", lambda name, ip: f"{PUBLIC_CLUSTER_NAME}-ilb")

# #######################
# Helper Functions
# #######################

def validate(path, body, info=MEMBER):
    return provisioner.validate_request({"rawPath": path, "body": json.dumps(body)}, info)

# #######################
# Test Functions
# #######################

# only developers manage the public cluster, even with older tokens that carry its name
@pytest.mark.parametrize("path", ["/deploy", "/extend", "/destroy", "/status", "/events"])
def test_member_cannot_manage_public_cluster(path):
    assert validate(path, {"cluster": PUBLIC_CLUSTER_NAME}) is None

@pytest.mark.parametrize("path", ["/deploy/user", "/destroy/user", "/status/user"])
def test_member_cannot_name_public_cluster_for_user_service(path):
    assert validate(path, {"cluster": PUBLIC_CLUSTER_NAME}) is None

@pytest.mark.parametrize("path", ["/destroy", "/status"])
def test_developer_can_manage_public_cluster(path):
    assert validate(path, {"cluster": PUBLIC_CLUSTER_NAME}, DEVELOPER)["cluster"] == PUBLIC_CLUSTER_NAME

def test_member_user_service_on_public_cluster():
    rqst = validate("/deploy/user", {"cluster": "sliderule", "node_capacity": 1, "ttl": 60})
    assert rqst["cluster"] == PUBLIC_CLUSTER_NAME

def test_member_manages_own_cluster():
    assert validate("/destroy", {"cluster": "alice"})["cluster"] == "alice"

# values written into user data scripts cannot carry shell metacharacters
DEPLOY = {"cluster": "alice", "node_capacity": 1, "ttl": 60}

@pytest.mark.parametrize("field, value", [
    ("version",         "latest$(id)"),
    ("version",         "v4.5.0;id"),
    ("version",         "`id`"),
    ("version",         "-latest"),
    ("version",         ""),
    ("version",         5),
    ("branch",          "main;id"),
    ("branch",          "main$(id)"),
    ("branch",          "../secrets"),
    ("branch",          "-x"),
    ("branch",          "a b"),
    ("allow_anonymous", "true"),
    ("allow_anonymous", "$(id)"),
    ("allow_anonymous", 1),
    ("is_public",       "true"),
])
def test_rejects_unsafe_script_values(field, value):
    assert validate("/deploy", DEPLOY | {field: value}) is None

@pytest.mark.parametrize("field, value", [
    ("version",         "latest"),
    ("version",         "unstable"),
    ("version",         "v4.5.0"),
    ("version",         "v5.0.0-rc.1"),
    ("branch",          "main"),
    ("branch",          "feature/new_thing"),
    ("branch",          "release-4.5"),
    ("allow_anonymous", True),
    ("is_public",       True),
])
def test_accepts_safe_script_values(field, value):
    assert validate("/deploy", DEPLOY | {field: value})[field] == value

def test_script_value_defaults():
    rqst = validate("/deploy", DEPLOY)
    assert (rqst["version"], rqst["branch"], rqst["allow_anonymous"], rqst["is_public"]) == ("latest", "main", False, False)

@pytest.mark.parametrize("path", ["/deploy/user", "/extend/user", "/destroy/user", "/status/user", "/events/user"])
def test_member_user_service_paths_on_public_cluster(path):
    assert validate(path, {"cluster": "sliderule", "node_capacity": 1, "ttl": 60})["cluster"] == PUBLIC_CLUSTER_NAME

# usernames carry the login provider and are written into user data scripts, so only safe names are accepted
@pytest.mark.parametrize("username", [
    "github:alice",
    "edl:jane_doe",
    "edl:jane.doe-2",
])
def test_accepts_username(username):
    assert validate("/deploy/user", {"cluster": "sliderule", "node_capacity": 1, "ttl": 60}, MEMBER | {"username": username}) is not None

@pytest.mark.parametrize("username", [
    "alice",                    # token issued before usernames were prefixed
    "gitlab:alice",             # unknown login provider
    "github:",
    "github:alice$(id)",
    "edl:jane doe",
    "edl:`id`",
    "github:" + "a" * 65,
    "<anonymous>",
    None,
])
def test_rejects_username(username):
    assert validate("/deploy/user", {"cluster": "sliderule", "node_capacity": 1, "ttl": 60}, MEMBER | {"username": username}) is None

# names derived from the username are valid AWS names
STACK_NAME_PATTERN = r"[A-Za-z][-A-Za-z0-9]{0,127}"     # CloudFormation stack name
SESSION_NAME_PATTERN = r"[\w+=,.@-]{2,64}"             # STS role session name
RULE_NAME_PATTERN = r"[.\-_A-Za-z0-9]{1,64}"            # EventBridge rule name

@pytest.mark.parametrize("username", ["github:alice", "edl:jane_doe", "edl:jane.doe-2"])
def test_user_asg_stack_name(username):
    import re
    stack_name = provisioner.build_user_asg_stack_name("sliderule-20261201120000-cluster", username)
    assert re.fullmatch(STACK_NAME_PATTERN, stack_name)
    assert re.fullmatch(RULE_NAME_PATTERN, provisioner.scheduler.build_rule_name(stack_name))
    assert stack_name == provisioner.build_user_asg_stack_name("sliderule-20261201120000-cluster", username) # stable, so the stack can be found again

def test_user_asg_stack_names_differ_by_provider():
    names = {provisioner.build_user_asg_stack_name("sliderule-20261201120000-cluster", u) for u in ["github:alice", "edl:alice"]}
    assert len(names) == 2

def test_s3access_session_name(monkeypatch):
    import re
    assume_role = mock.MagicMock(return_value={"Credentials": {"AccessKeyId": "a", "SecretAccessKey": "s", "SessionToken": "t", "Expiration": mock.MagicMock(isoformat=lambda: "2026-12-04T00:00:00")}})
    monkeypatch.setattr(provisioner, "sts", mock.MagicMock(assume_role=assume_role))
    event = {"requestContext": {"authorizer": {"jwt": {"claims": {"sub": "edl:jane.doe-2", "org_roles": "[member]"}}}}}
    assert provisioner.lambda_s3access(event, None)["statusCode"] == 200
    assert re.fullmatch(SESSION_NAME_PATTERN, assume_role.call_args.kwargs["RoleSessionName"])

# the 30 character cluster limit keeps every rule name within EventBridge's 64 characters
@pytest.mark.parametrize("cluster", [
    "sliderule-20261201120000",     # public cluster (24 characters)
    "a" * 30,                       # longest cluster name
])
def test_rule_names_fit_eventbridge(cluster):
    import re
    for stack_name in [provisioner.build_cluster_stack_name(cluster), provisioner.build_user_asg_stack_name(provisioner.build_cluster_stack_name(cluster), "github:alice")]:
        rule_name = provisioner.scheduler.build_rule_name(stack_name)
        assert re.fullmatch(RULE_NAME_PATTERN, rule_name), rule_name

def test_cluster_name_limit():
    assert provisioner.valid_cluster_name("a" * 30)
    assert not provisioner.valid_cluster_name("a" * 31)
    assert validate("/destroy", {"cluster": "a" * 31}, DEVELOPER) is None

def test_hash_is_16_hex_characters():
    import re
    assert re.fullmatch(r"[0-9a-f]{16}", provisioner.generate_hash("github:alice"))

# user asg stack names come from a hash of the username, so a stack is only acted on for the user it was created for
def describe_stacks(owner):
    """
    Fake describe_stacks: a user asg stack created for owner, or no stack when owner is None
    """
    import botocore.exceptions
    def describe(StackName):
        if owner is None:
            raise botocore.exceptions.ClientError({"Error": {"Code": "ValidationError", "Message": f"Stack with id {StackName} does not exist"}}, "DescribeStacks")
        return {"Stacks": [{"StackName": StackName, "Parameters": [{"ParameterKey": "Username", "ParameterValue": owner}]}]}
    return describe

@pytest.mark.parametrize("owner, expected", [
    ("github:alice",    True),      # alice's own stack
    ("edl:mallory",     False),     # someone else's stack under the same name
    (None,              True),      # no stack yet
])
def test_is_user_asg_owner(monkeypatch, owner, expected):
    monkeypatch.setattr(provisioner, "cf", mock.MagicMock(describe_stacks=mock.MagicMock(side_effect=describe_stacks(owner))))
    assert provisioner.is_user_asg_owner("sliderule-20261201120000", "github:alice") == expected

def test_is_user_asg_owner_other_errors_raise(monkeypatch):
    import botocore.exceptions
    error = botocore.exceptions.ClientError({"Error": {"Code": "Throttling", "Message": "Rate exceeded"}}, "DescribeStacks")
    monkeypatch.setattr(provisioner, "cf", mock.MagicMock(describe_stacks=mock.MagicMock(side_effect=error)))
    with pytest.raises(botocore.exceptions.ClientError):
        provisioner.is_user_asg_owner("sliderule-20261201120000", "github:alice")

def gateway(path, username, body):
    claims = {"sub": username, "org_roles": "[member]", "aud": "[alice]", "max_nodes": "10", "max_ttl": "720"}
    return provisioner.lambda_gateway({"requestContext": {"authorizer": {"jwt": {"claims": claims}}}, "rawPath": path, "body": json.dumps(body)}, None)

@pytest.mark.parametrize("path", ["/deploy/user", "/extend/user", "/destroy/user", "/status/user", "/events/user"])
def test_gateway_rejects_other_users_stack(monkeypatch, path):
    monkeypatch.setattr(provisioner, "cf", mock.MagicMock(describe_stacks=mock.MagicMock(side_effect=describe_stacks("edl:mallory"))))
    handlers = {name: mock.MagicMock(return_value=provisioner.json_response(200, {})) for name in ["deploy_handler", "extend_handler", "lambda_destroy", "status_handler", "events_handler"]}
    for name, handler in handlers.items():
        monkeypatch.setattr(provisioner, name, handler)
    rsps = gateway(path, "github:alice", {"cluster": "sliderule", "node_capacity": 1, "ttl": 60})
    assert rsps["statusCode"] == 403
    assert not any(handler.called for handler in handlers.values())

def test_gateway_allows_own_stack(monkeypatch):
    monkeypatch.setattr(provisioner, "cf", mock.MagicMock(describe_stacks=mock.MagicMock(side_effect=describe_stacks("github:alice"))))
    status_handler = mock.MagicMock(return_value=provisioner.json_response(200, {}))
    monkeypatch.setattr(provisioner, "status_handler", status_handler)
    assert gateway("/status/user", "github:alice", {"cluster": "sliderule"})["statusCode"] == 200
    assert status_handler.call_args.args[0]["cluster"] == PUBLIC_CLUSTER_NAME
