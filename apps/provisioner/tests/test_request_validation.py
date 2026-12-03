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
    "username": "alice",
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

@pytest.mark.parametrize("path", ["/deploy/alice", "/destroy/alice", "/status/alice"])
def test_member_cannot_name_public_cluster_for_user_service(path):
    assert validate(path, {"cluster": PUBLIC_CLUSTER_NAME}) is None

@pytest.mark.parametrize("path", ["/destroy", "/status"])
def test_developer_can_manage_public_cluster(path):
    assert validate(path, {"cluster": PUBLIC_CLUSTER_NAME}, DEVELOPER)["cluster"] == PUBLIC_CLUSTER_NAME

def test_member_user_service_on_public_cluster():
    rqst = validate("/deploy/alice", {"cluster": "sliderule", "node_capacity": 1, "ttl": 60})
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
