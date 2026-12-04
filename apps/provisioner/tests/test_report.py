"""
Offline tests for the cluster report; needs no AWS resources:
    pixi run pytest tests/test_report.py
"""

import os
import json
from unittest import mock
import pytest

os.environ.setdefault("AWS_DEFAULT_REGION", "us-east-1")
with mock.patch("boto3.client"), mock.patch("boto3.resource"):
    import provisioner

# #######################
# Helper Functions
# #######################

def stack(name, parameters, status="CREATE_COMPLETE"):
    return {
        "StackName": name,
        "StackStatus": status,
        "Parameters": [{"ParameterKey": k, "ParameterValue": v} for k, v in parameters.items()]
    }

STACKS = [
    stack("mycluster-cluster", {"Cluster": "mycluster", "Version": "latest"}),                              # the cluster itself, no Username
    stack("mycluster-cluster-alice", {"Cluster": "mycluster", "Username": "alice"}),
    stack("mycluster-cluster-dash-name", {"Cluster": "mycluster", "Username": "dash-name"}),                # username with a dash
    stack("mycluster-cluster-u0123456789abcdef", {"Cluster": "mycluster", "Username": "edl:carol"}),       # name not derived from the username
    stack("mycluster-cluster-gone", {"Cluster": "mycluster", "Username": "gone"}, "DELETE_IN_PROGRESS"),
    stack("othercluster-cluster-dave", {"Cluster": "othercluster", "Username": "dave"}),
]

# #######################
# Fixtures
# #######################

@pytest.fixture
def aws(monkeypatch):
    monkeypatch.setattr(provisioner, "get_instances_by_name", lambda name: [{"Tags": [{"Key": "Name", "Value": "mycluster-ilb"}]}])
    paginator = mock.MagicMock()
    paginator.paginate.return_value = [{"Stacks": STACKS[:3]}, {"Stacks": STACKS[3:]}] # two pages
    monkeypatch.setattr(provisioner, "cf", mock.MagicMock(get_paginator=mock.MagicMock(return_value=paginator)))
    status_handler = mock.MagicMock(side_effect=lambda rqst, kind: provisioner.json_response(200, {"current_nodes": 1, "node_capacity": 1}))
    monkeypatch.setattr(provisioner, "status_handler", status_handler)
    return status_handler

# #######################
# Test Functions
# #######################

def test_report_lists_users_from_stack_parameter(aws):
    report = json.loads(provisioner.report_clusters_handler(None)["body"])
    assert sorted(report["mycluster"]["users"]) == ["alice", "dash-name", "edl:carol"]
    user_requests = [call.args[0] for call in aws.call_args_list if call.args[1] == 'user']
    assert sorted(r["username"] for r in user_requests) == ["alice", "dash-name", "edl:carol"]
    assert all(r["cluster"] == "mycluster" for r in user_requests)

def test_get_stack_parameter():
    assert provisioner.get_stack_parameter(STACKS[1], "Username") == "alice"
    assert provisioner.get_stack_parameter(STACKS[0], "Username") is None
    assert provisioner.get_stack_parameter({"StackName": "no-parameters"}, "Username") is None

def test_get_cluster_stack_names_unchanged(aws):
    assert provisioner.get_cluster_stack_names("mycluster-cluster") == [
        "mycluster-cluster", "mycluster-cluster-alice", "mycluster-cluster-dash-name", "mycluster-cluster-u0123456789abcdef"
    ]
