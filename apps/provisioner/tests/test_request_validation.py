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
    names = {provisioner.build_user_asg_stack_name("sliderule-cluster", u) for u in ["github:alice", "edl:alice"]}
    assert len(names) == 2

def test_s3access_session_name(monkeypatch):
    import re
    assume_role = mock.MagicMock(return_value={"Credentials": {"AccessKeyId": "a", "SecretAccessKey": "s", "SessionToken": "t", "Expiration": mock.MagicMock(isoformat=lambda: "2026-12-04T00:00:00")}})
    monkeypatch.setattr(provisioner, "sts", mock.MagicMock(assume_role=assume_role))
    event = {"requestContext": {"authorizer": {"jwt": {"claims": {"sub": "edl:jane.doe-2", "org_roles": "[member]"}}}}}
    assert provisioner.lambda_s3access(event, None)["statusCode"] == 200
    assert re.fullmatch(SESSION_NAME_PATTERN, assume_role.call_args.kwargs["RoleSessionName"])

@pytest.mark.parametrize("stack_name", [
    "sliderule-20261201120000-cluster",                             # cluster rules keep their names, so existing rules are still found
    "sliderule-20261201120000-cluster-" + "0" * 24,                 # user asg stack, 66 characters with the suffix
    "a" * 40 + "-cluster-" + "0" * 24,                              # longest cluster name
])
def test_rule_names_fit_eventbridge(stack_name):
    import re
    rule_name = provisioner.scheduler.build_rule_name(stack_name)
    assert re.fullmatch(RULE_NAME_PATTERN, rule_name)
    assert rule_name == provisioner.scheduler.build_rule_name(stack_name) # stable, so the rule can be found again
    if len(f"{stack_name}-shutdown") <= 64:
        assert rule_name == f"{stack_name}-shutdown"

def test_long_rule_names_differ():
    names = {provisioner.scheduler.build_rule_name("a" * 40 + "-cluster-" + h * 24) for h in "01"}
    assert len(names) == 2
