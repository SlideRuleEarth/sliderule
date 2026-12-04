"""
Tests of the provisioner's request handlers and scheduler against the fake AWS (moto).

moto cannot build the real cluster.yml and userasg.yml (custom resources, SSM image lookups),
so create_stack is recorded and a placeholder stack with the same parameters is created in its
place; everything after that (status, events, extend, destroy, report) runs against moto.
Tests marked xfail(strict=True) demonstrate a bug: they fail once the bug is fixed, as a prompt
to remove the marker.
"""

import os
import io
import json
import gzip
import uuid
import base64
import zipfile
from datetime import datetime, timedelta, timezone
from unittest import mock

import boto3
import botocore.exceptions
import pytest
import yaml
from moto.core import DEFAULT_ACCOUNT_ID
from moto.ses.models import ses_backends

import provisioner
import scheduler

# #######################
# Globals
# #######################

MEMBER = "github:member-user"
REGION = os.environ["AWS_DEFAULT_REGION"]

# #######################
# Helper Functions
# #######################

def new_cluster_name(prefix="c"):
    return f"{prefix}{uuid.uuid4().hex[:12]}"

def public_cluster_name():
    return f"sliderule-{datetime.now(timezone.utc).strftime('%Y%m%d')}{uuid.uuid4().int % 10**6:06d}" # sliderule-<14 digits>, like cluster-deploy-candidate

def gateway(path, body=None, username=MEMBER, roles="[member]", aud=None, max_nodes=10, max_ttl=720):
    claims = {"sub": username, "org_roles": roles, "max_nodes": str(max_nodes), "max_ttl": str(max_ttl)}
    if aud is not None:
        claims["aud"] = aud
    event = {"requestContext": {"authorizer": {"jwt": {"claims": claims}}}, "rawPath": path, "body": json.dumps(body) if body is not None else ""}
    return provisioner.lambda_gateway(event, None)

def decode_user_data(user_data):
    return gzip.decompress(base64.b64decode(user_data)).decode()

def sent_emails():
    return ses_backends[DEFAULT_ACCOUNT_ID][REGION].sent_messages

def template_parameters(template_file):
    """
    Returns (all, required) parameter names of a CloudFormation template (intrinsic tags like !Ref are ignored)
    """
    class Loader(yaml.SafeLoader):
        pass
    Loader.add_multi_constructor("!", lambda loader, suffix, node: None)
    parameters = yaml.load(open(template_file), Loader=Loader)["Parameters"]
    return set(parameters), {name for name, spec in parameters.items() if "Default" not in spec}

def check_template_parameters(template_file, sent):
    every, required = template_parameters(template_file)
    assert set(sent) <= every, f"sent parameters {set(sent) - every} are not in {template_file}"
    assert required <= set(sent), f"required parameters {required - set(sent)} of {template_file} were not sent"

# #######################
# Fixtures
# #######################

class RecordingCloudFormation:
    """
    The fake CloudFormation, except create_stack records the request and creates a placeholder stack with the same parameters
    """
    def __init__(self):
        self.client = boto3.client("cloudformation")
        self.created = {}
    def __getattr__(self, name):
        return getattr(self.client, name)
    def create_stack(self, StackName, TemplateBody, Parameters, **kwargs):
        self.created[StackName] = {"template": TemplateBody, "parameters": {p["ParameterKey"]: p["ParameterValue"] for p in Parameters}}
        placeholder = {
            "Parameters": {p["ParameterKey"]: {"Type": "String"} for p in Parameters},
            "Resources": {"Placeholder": {"Type": "AWS::SNS::Topic"}}
        }
        return self.client.create_stack(StackName=StackName, TemplateBody=json.dumps(placeholder), Parameters=Parameters)

@pytest.fixture
def cloudformation(monkeypatch):
    cf = RecordingCloudFormation()
    monkeypatch.setattr(provisioner, "cf", cf)
    return cf

# stand-in for a deployed cluster stack, with the resources a user asg deployment reads
CLUSTER_TEMPLATE = {
    "Parameters": {"Cluster": {"Type": "String"}},
    "Resources": {
        "Vpc":              {"Type": "AWS::EC2::VPC", "Properties": {"CidrBlock": "10.0.0.0/16"}},
        "ClusterSubnet":    {"Type": "AWS::EC2::Subnet", "Properties": {"VpcId": {"Ref": "Vpc"}, "CidrBlock": "10.0.0.0/18"}},
        "SpotSubnetA":      {"Type": "AWS::EC2::Subnet", "Properties": {"VpcId": {"Ref": "Vpc"}, "CidrBlock": "10.0.64.0/20"}},
        "SpotSubnetB":      {"Type": "AWS::EC2::Subnet", "Properties": {"VpcId": {"Ref": "Vpc"}, "CidrBlock": "10.0.80.0/20"}},
        "SpotSubnetC":      {"Type": "AWS::EC2::Subnet", "Properties": {"VpcId": {"Ref": "Vpc"}, "CidrBlock": "10.0.96.0/20"}},
        "ClusterNodeSG":    {"Type": "AWS::EC2::SecurityGroup", "Properties": {"GroupDescription": "cluster nodes", "VpcId": {"Ref": "Vpc"}}},
        "NodeRole":         {"Type": "AWS::IAM::Role", "Properties": {"AssumeRolePolicyDocument": {"Version": "2012-10-17", "Statement": [{"Effect": "Allow", "Principal": {"Service": "ec2.amazonaws.com"}, "Action": "sts:AssumeRole"}]}}},
        "InstanceProfile":  {"Type": "AWS::IAM::InstanceProfile", "Properties": {"Roles": [{"Ref": "NodeRole"}]}},
    }
}

_image_id = None

def launch_instances(name, count=1, tags=None):
    global _image_id
    ec2 = boto3.client("ec2")
    if _image_id is None: # searching the fake image catalog is slow, so it is done once
        _image_id = ec2.describe_images(Owners=["amazon"], MaxResults=5)["Images"][0]["ImageId"]
    image = _image_id
    reservation = ec2.run_instances(ImageId=image, MinCount=count, MaxCount=count, TagSpecifications=[{
        "ResourceType": "instance",
        "Tags": [{"Key": "Name", "Value": name}] + [{"Key": k, "Value": v} for k, v in (tags or {}).items()]
    }])
    return reservation["Instances"]

def create_cluster(name, nodes=2, tags=None):
    """
    A deployed cluster: its stack, its load balancer (tagged as cluster.yml tags it), and its nodes
    """
    boto3.client("cloudformation").create_stack(StackName=f"{name}-cluster", TemplateBody=json.dumps(CLUSTER_TEMPLATE), Parameters=[{"ParameterKey": "Cluster", "ParameterValue": name}])
    ilb = launch_instances(f"{name}-ilb", tags={"Version": "latest", "AllowAnonymous": "false", "IsPublic": "true", "NodeCapacity": str(nodes), "SpotCapacity": "1"} | (tags or {}))[0]
    if nodes:
        launch_instances(f"{name}-node", count=nodes)
    return ilb

@pytest.fixture
def cluster():
    name = new_cluster_name()
    create_cluster(name)
    return name

@pytest.fixture
def public_cluster(monkeypatch):
    """
    The live public cluster: requests for cluster "sliderule" resolve to it through DNS and its load balancer's address
    """
    name = public_cluster_name()
    ilb = create_cluster(name)
    monkeypatch.setattr(provisioner.socket, "gethostbyname", lambda host: ilb["PublicIpAddress"])
    return name

def terminate_cluster_instances(name):
    """
    Terminates a cluster's instances, as CloudFormation does when it deletes the cluster's stacks
    """
    ec2 = boto3.client("ec2")
    reservations = ec2.describe_instances(Filters=[{"Name": "tag:Name", "Values": [f"{name}-*"]}])["Reservations"]
    ids = [i["InstanceId"] for r in reservations for i in r["Instances"]]
    if ids:
        ec2.terminate_instances(InstanceIds=ids)

def stack_exists(name):
    try:
        status = boto3.client("cloudformation").describe_stacks(StackName=name)["Stacks"][0]["StackStatus"]
        return status not in ("DELETE_COMPLETE", "DELETE_IN_PROGRESS")
    except botocore.exceptions.ClientError:
        return False

def rule_exists(name):
    try:
        boto3.client("events").describe_rule(Name=name)
        return True
    except botocore.exceptions.ClientError:
        return False

# #######################
# Deploy
# #######################

def test_deploy_cluster(cloudformation):
    name = new_cluster_name()
    rsps = gateway("/deploy", {"cluster": name, "node_capacity": 2, "spot_capacity": 1, "ttl": 60, "is_public": True}, aud=f"[{name}]")
    assert rsps["statusCode"] == 200, rsps
    sent = cloudformation.created[f"{name}-cluster"]["parameters"]
    assert sent | {} == sent and {k: sent[k] for k in ["Cluster", "NodeCapacity", "SpotNodeCapacity", "TTL", "IsPublic", "AllowAnonymous", "Version", "Domain"]} == {
        "Cluster": name, "NodeCapacity": "2", "SpotNodeCapacity": "1", "TTL": "60", "IsPublic": "true", "AllowAnonymous": "false", "Version": "latest", "Domain": "localhost"}
    assert sent["DestroyLambdaArn"].endswith(":provisioner-test-destroy") and sent["ScheduleLambdaArn"].endswith(":provisioner-test-schedule")
    ilb_script = decode_user_data(sent["IlbUserData"])
    assert "- IS_PUBLIC=true" in ilb_script and "- CLUSTER=" + name in ilb_script and "/ilb:latest" in ilb_script
    assert f"- SERVICE={name}" in decode_user_data(sent["NodeUserData"]) # cluster nodes serve the cluster
    assert sent_emails()[-1].subject == f"SlideRule Cluster Deployed ({name}/{MEMBER}/2/60)"

def test_deploy_cluster_parameters_match_template(cloudformation):
    name = new_cluster_name()
    assert gateway("/deploy", {"cluster": name, "node_capacity": 1, "ttl": 60}, aud=f"[{name}]")["statusCode"] == 200
    check_template_parameters("cluster.yml", cloudformation.created[f"{name}-cluster"]["parameters"])

def test_deploy_cluster_not_allowed():
    name = new_cluster_name()
    assert gateway("/deploy", {"cluster": name, "node_capacity": 1, "ttl": 60}, aud="[someothercluster]")["statusCode"] == 403

def test_deploy_user_on_public_cluster(cloudformation, public_cluster):
    rsps = gateway("/deploy/user", {"cluster": "sliderule", "node_capacity": 2, "spot_capacity": 1, "ttl": 60})
    assert rsps["statusCode"] == 200, rsps
    stack_name = provisioner.build_user_asg_stack_name(f"{public_cluster}-cluster", MEMBER)
    sent = cloudformation.created[stack_name]["parameters"]
    check_template_parameters("userasg.yml", sent)
    assert (sent["Cluster"], sent["Username"], sent["NodeCapacity"], sent["SpotCapacity"], sent["TTL"]) == (public_cluster, MEMBER, "2", "1", "60")
    resources = provisioner.get_stack_resources(f"{public_cluster}-cluster")
    assert sent["ClusterSubnet"] == resources["ClusterSubnet"]
    assert sent["SpotSubnets"].split(",") == [resources[s] for s in ["ClusterSubnet", "SpotSubnetA", "SpotSubnetB", "SpotSubnetC"]]
    assert (sent["ClusterNodeSG"], sent["InstanceProfile"]) == (resources["ClusterNodeSG"], resources["InstanceProfile"])
    node_script = decode_user_data(sent["NodeUserData"])
    assert f"- CLUSTER={public_cluster}" in node_script and f"- SERVICE={MEMBER}" in node_script # user nodes register under the username
    assert sent_emails()[-1].subject == f"SlideRule Cluster Expanded ({public_cluster}/{MEMBER}/2/60)"

def test_deploy_user_cluster_without_spot_subnets(cloudformation):
    name = new_cluster_name()
    template = json.loads(json.dumps(CLUSTER_TEMPLATE))
    for subnet in ["SpotSubnetA", "SpotSubnetB", "SpotSubnetC"]:
        del template["Resources"][subnet]
    boto3.client("cloudformation").create_stack(StackName=f"{name}-cluster", TemplateBody=json.dumps(template), Parameters=[{"ParameterKey": "Cluster", "ParameterValue": name}])
    assert gateway("/deploy/user", {"cluster": name, "node_capacity": 1, "ttl": 60}, aud=f"[{name}]")["statusCode"] == 200
    sent = cloudformation.created[provisioner.build_user_asg_stack_name(f"{name}-cluster", MEMBER)]["parameters"]
    assert sent["SpotSubnets"] == sent["ClusterSubnet"] # older clusters only have the cluster subnet

@pytest.mark.xfail(strict=True, reason="BUG: deploy requests without ttl (or node_capacity) are accepted, and the provisioner sends the CloudFormation Number parameter TTL as the string 'None'")
def test_deploy_requires_ttl(cloudformation):
    name = new_cluster_name()
    rsps = gateway("/deploy", {"cluster": name, "node_capacity": 1}, aud=f"[{name}]")
    sent = cloudformation.created.get(f"{name}-cluster", {}).get("parameters", {})
    assert rsps["statusCode"] == 400 or sent.get("TTL") != "None"

def test_deploy_test_runner(cloudformation):
    rsps = gateway("/test", {"branch": "main"})
    try:
        assert rsps["statusCode"] == 200, rsps
        sent = cloudformation.created["testrunner"]["parameters"]
        check_template_parameters("testrunner.yml", sent)
        script = decode_user_data(sent["TestRunnerUserData"])
        assert "git checkout main" in script and sent["DeployDate"] in script
    finally:
        boto3.client("cloudformation").delete_stack(StackName="testrunner") # fixed name, so only one can exist

def test_deploy_test_runner_members_only():
    assert gateway("/test", {"branch": "main"}, roles="[affiliate]")["statusCode"] == 404

# #######################
# Extend and Status
# #######################

def test_extend_and_status_cluster(cluster):
    before = datetime.now(timezone.utc)
    assert gateway("/extend", {"cluster": cluster, "ttl": 120}, aud=f"[{cluster}]")["statusCode"] == 200
    rsps = gateway("/status", {"cluster": cluster}, aud=f"[{cluster}]")
    assert rsps["statusCode"] == 200
    status = json.loads(rsps["body"])
    assert status["response"]["StackName"] == f"{cluster}-cluster"
    assert (status["current_nodes"], status["version"], status["node_capacity"], status["spot_capacity"], status["is_public"], status["allow_anonymous"]) == (2, "latest", "2", "1", "true", "false")
    shutdown = datetime.fromisoformat(status["auto_shutdown"])
    assert before + timedelta(minutes=119) <= shutdown <= before + timedelta(minutes=122)

def test_extend_and_status_user(cloudformation, public_cluster):
    assert gateway("/deploy/user", {"cluster": "sliderule", "node_capacity": 3, "spot_capacity": 2, "ttl": 60})["statusCode"] == 200
    launch_instances(f"{public_cluster}-node-{MEMBER}", count=3) # what the user asg launches
    before = datetime.now(timezone.utc)
    assert gateway("/extend/user", {"cluster": "sliderule", "ttl": 30})["statusCode"] == 200
    status = json.loads(gateway("/status/user", {"cluster": "sliderule"})["body"])
    assert (status["node_capacity"], status["spot_capacity"], status["current_nodes"]) == ("3", "2", 3)
    shutdown = datetime.fromisoformat(status["auto_shutdown"])
    assert before + timedelta(minutes=29) <= shutdown <= before + timedelta(minutes=32)

def test_status_without_shutdown_rule(cluster):
    status = json.loads(gateway("/status", {"cluster": cluster}, aud=f"[{cluster}]")["body"])
    assert status["auto_shutdown"] is None

def test_status_unknown_cluster():
    name = new_cluster_name()
    rsps = gateway("/status", {"cluster": name}, aud=f"[{name}]")
    assert rsps["statusCode"] == 404
    assert json.loads(rsps["body"])["error"] == "does not exist"

def test_unhandled_error_is_500(monkeypatch, cluster):
    monkeypatch.setattr(provisioner, "status_handler", mock.MagicMock(side_effect=RuntimeError("boom")))
    rsps = gateway("/status", {"cluster": cluster}, aud=f"[{cluster}]")
    assert rsps["statusCode"] == 500

# #######################
# Events
# #######################

def test_events(cloudformation, cluster, public_cluster):
    events = json.loads(gateway("/events", {"cluster": cluster}, aud=f"[{cluster}]")["body"])
    assert events and all(e["StackName"] == f"{cluster}-cluster" for e in events)
    assert all(isinstance(e["Timestamp"], str) for e in events) # datetimes are cleaned for json
    assert gateway("/deploy/user", {"cluster": "sliderule", "node_capacity": 1, "ttl": 60})["statusCode"] == 200
    events = json.loads(gateway("/events/user", {"cluster": "sliderule"})["body"])
    assert events and all(e["StackName"] == provisioner.build_user_asg_stack_name(f"{public_cluster}-cluster", MEMBER) for e in events)

# #######################
# Destroy
# #######################

def test_destroy_user(cloudformation, public_cluster):
    assert gateway("/deploy/user", {"cluster": "sliderule", "node_capacity": 1, "ttl": 60})["statusCode"] == 200
    assert gateway("/extend/user", {"cluster": "sliderule", "ttl": 60})["statusCode"] == 200 # creates the shutdown rule
    user_stack = provisioner.build_user_asg_stack_name(f"{public_cluster}-cluster", MEMBER)
    assert stack_exists(user_stack) and rule_exists(scheduler.build_rule_name(user_stack))
    state = gateway("/destroy/user", {"cluster": "sliderule"})
    assert state["status"] is True
    assert not stack_exists(user_stack) and not rule_exists(scheduler.build_rule_name(user_stack))
    assert stack_exists(f"{public_cluster}-cluster") # the cluster itself is untouched

def test_destroy_cluster(cloudformation):
    name = new_cluster_name()
    create_cluster(name)
    assert gateway("/deploy/user", {"cluster": name, "node_capacity": 1, "ttl": 60}, aud=f"[{name}]")["statusCode"] == 200
    user_stack = provisioner.build_user_asg_stack_name(f"{name}-cluster", MEMBER)
    state = gateway("/destroy", {"cluster": name}, aud=f"[{name}]")
    assert state["status"] is True
    terminate_cluster_instances(name)
    assert not stack_exists(f"{name}-cluster") and not stack_exists(user_stack) # the cluster and its user capacity

def test_scheduled_destroy_by_stack_name(cluster):
    state = provisioner.lambda_destroy({"stack_name": f"{cluster}-cluster"}, None) # how the shutdown rule invokes it
    terminate_cluster_instances(cluster)
    assert state["status"] is True and not stack_exists(f"{cluster}-cluster")

@pytest.mark.xfail(strict=True, reason="BUG: a cluster's stacks are found by name prefix, so destroying cluster X also destroys any cluster named X-cluster...")
def test_destroy_only_destroys_its_own_cluster():
    name = new_cluster_name()
    other = f"{name}-cluster2" # a valid, different cluster name; its stack is <name>-cluster2-cluster
    create_cluster(name)
    create_cluster(other)
    try:
        assert gateway("/destroy", {"cluster": name}, aud=f"[{name}]")["status"] is True
        assert stack_exists(f"{other}-cluster")
    finally:
        for c in [name, other]:
            provisioner.lambda_destroy({"stack_name": f"{c}-cluster"}, None)
            terminate_cluster_instances(c)

@pytest.mark.xfail(strict=True, reason="BUG: same prefix match as destroy: cluster X's report picks up the user stacks of a cluster named X-cluster..., then fails looking for them under X")
def test_report_only_lists_its_own_users(cloudformation):
    name = new_cluster_name()
    other = f"{name}-cluster2"
    create_cluster(name)
    create_cluster(other)
    try:
        assert gateway("/deploy/user", {"cluster": other, "node_capacity": 1, "ttl": 60}, aud=f"[{other}]")["statusCode"] == 200
        rsps = gateway(f"/report/clusters/{name}", {"cluster": name}, aud=f"[{name}]")
        assert rsps["statusCode"] == 200, rsps["body"]
        assert json.loads(rsps["body"])[name]["users"] == {}
    finally:
        for c in [other, name]:
            provisioner.lambda_destroy({"stack_name": f"{c}-cluster"}, None)
            terminate_cluster_instances(c)

# #######################
# Reports
# #######################

def test_report_clusters(cloudformation, cluster, public_cluster):
    assert gateway("/deploy/user", {"cluster": "sliderule", "node_capacity": 2, "spot_capacity": 1, "ttl": 60})["statusCode"] == 200
    report = json.loads(gateway("/report/clusters")["body"])
    assert report[public_cluster]["version"] == "latest"
    assert report[public_cluster]["users"][MEMBER]["node_capacity"] == "2"
    assert cluster in report
    one = json.loads(gateway(f"/report/clusters/{cluster}", {"cluster": cluster}, aud=f"[{cluster}]")["body"])
    assert list(one) == [cluster]

def test_report_clusters_members_only():
    assert gateway("/report/clusters", roles="[affiliate]")["statusCode"] == 404

def test_report_tests():
    summary = {"passed": 10, "failed": 0}
    boto3.client("s3").put_object(Bucket=os.environ["PROJECT_BUCKET"], Key="testrunner/main-summary.json", Body=json.dumps(summary))
    rsps = gateway("/report/tests", {"branch": "main"})
    assert rsps["statusCode"] == 200 and json.loads(rsps["body"]) == summary

@pytest.mark.xfail(strict=True, reason="BUG: report_tests_handler downloads to /tmp/<branch>-summary.json, which fails for branch names with a '/' (which validate_request accepts)")
def test_report_tests_branch_with_slash():
    summary = {"passed": 1, "failed": 0}
    boto3.client("s3").put_object(Bucket=os.environ["PROJECT_BUCKET"], Key="testrunner/feature/new-thing-summary.json", Body=json.dumps(summary))
    rsps = gateway("/report/tests", {"branch": "feature/new-thing"})
    assert rsps["statusCode"] == 200

# #######################
# S3 Access
# #######################

@pytest.fixture
def sts(monkeypatch):
    """
    The fake STS, recording each assume_role request
    """
    real = boto3.client("sts")
    calls = []
    def assume_role(**kwargs):
        calls.append(kwargs)
        return real.assume_role(**kwargs)
    monkeypatch.setattr(provisioner, "sts", mock.MagicMock(assume_role=assume_role))
    return calls

def s3access(roles):
    return provisioner.lambda_s3access({"requestContext": {"authorizer": {"jwt": {"claims": {"sub": MEMBER, "org_roles": roles}}}}}, None)

@pytest.mark.parametrize("roles, actions", [
    ("[member]",    {"s3:GetObject", "s3:ListBucket"}),
    ("[affiliate]", {"s3:GetObject"}),
])
def test_s3access(sts, roles, actions):
    rsps = s3access(roles)
    assert rsps["statusCode"] == 200
    assert {"access_key_id", "secret_access_key", "session_token", "expiration"} <= set(json.loads(rsps["body"]))
    policy = json.loads(sts[-1]["Policy"])
    assert {s["Action"] for s in policy["Statement"]} == actions
    assert sts[-1]["RoleArn"] == os.environ["FEDERATED_S3_ACCESS_ARN"]

def test_s3access_guest(sts):
    assert s3access("[]")["statusCode"] == 403
    assert sts == []

# #######################
# Scheduler
# #######################

@pytest.fixture
def cfn_responses(monkeypatch):
    """
    The responses the scheduler sends back to CloudFormation
    """
    responses = []
    def request(method, url, headers=None, body=None):
        responses.append(json.loads(body))
        return mock.MagicMock(status=200)
    monkeypatch.setattr(scheduler, "_http", mock.MagicMock(request=request))
    return responses

@pytest.fixture
def destroy_lambda():
    iam = boto3.client("iam")
    role = iam.create_role(RoleName=f"destroy-{uuid.uuid4().hex[:8]}", AssumeRolePolicyDocument=json.dumps({"Version": "2012-10-17", "Statement": [{"Effect": "Allow", "Principal": {"Service": "lambda.amazonaws.com"}, "Action": "sts:AssumeRole"}]}))
    code = io.BytesIO()
    with zipfile.ZipFile(code, "w") as z:
        z.writestr("handler.py", "def handler(event, context): pass")
    return boto3.client("lambda").create_function(FunctionName=f"destroy-{uuid.uuid4().hex[:8]}", Runtime="python3.13", Role=role["Role"]["Arn"], Handler="handler.handler", Code={"ZipFile": code.getvalue()})["FunctionArn"]

def schedule_event(request_type, stack_name, destroy_lambda_arn, minutes="60"):
    return {
        "RequestType": request_type, "ResponseURL": "https://cloudformation-response.example.com/", "StackId": f"arn:aws:cloudformation:{REGION}:{DEFAULT_ACCOUNT_ID}:stack/{stack_name}/1",
        "RequestId": "request-1", "LogicalResourceId": "AutoShutdownCustomResource",
        "ResourceProperties": {"StackName": stack_name, "DeleteAfterMinutes": minutes, "DeletionLambdaArn": destroy_lambda_arn}
    }

SCHEDULE_CONTEXT = mock.MagicMock(log_stream_name="log-stream", invoked_function_arn=f"arn:aws:lambda:{REGION}:{DEFAULT_ACCOUNT_ID}:function:schedule")

def test_schedule_create(cfn_responses, destroy_lambda):
    stack_name = f"{new_cluster_name()}-cluster"
    before = datetime.now(timezone.utc)
    scheduler.lambda_schedule(schedule_event("Create", stack_name, destroy_lambda, "90"), SCHEDULE_CONTEXT)
    assert cfn_responses[-1]["Status"] == "SUCCESS", cfn_responses[-1]
    rule_name = scheduler.build_rule_name(stack_name)
    shutdown = datetime.fromisoformat(scheduler.get_next_trigger_time(rule_name))
    assert before + timedelta(minutes=89) <= shutdown <= before + timedelta(minutes=92)
    targets = boto3.client("events").list_targets_by_rule(Rule=rule_name)["Targets"]
    assert targets[0]["Arn"] == destroy_lambda and json.loads(targets[0]["Input"]) == {"stack_name": stack_name}
    policy = json.loads(boto3.client("lambda").get_policy(FunctionName=destroy_lambda)["Policy"])
    assert any(s["Sid"] == f"{rule_name}-permission" for s in policy["Statement"])

def test_schedule_update_again(cfn_responses, destroy_lambda):
    stack_name = f"{new_cluster_name()}-cluster"
    scheduler.lambda_schedule(schedule_event("Create", stack_name, destroy_lambda), SCHEDULE_CONTEXT)
    scheduler.lambda_schedule(schedule_event("Update", stack_name, destroy_lambda), SCHEDULE_CONTEXT) # permission already exists
    assert [r["Status"] for r in cfn_responses] == ["SUCCESS", "SUCCESS"]

def test_schedule_delete(cfn_responses, destroy_lambda):
    stack_name = f"{new_cluster_name()}-cluster"
    scheduler.lambda_schedule(schedule_event("Delete", stack_name, destroy_lambda), SCHEDULE_CONTEXT)
    assert cfn_responses[-1]["Status"] == "SUCCESS"
    assert not rule_exists(scheduler.build_rule_name(stack_name))

def test_schedule_failure_reported(cfn_responses, destroy_lambda):
    scheduler.lambda_schedule(schedule_event("Create", f"{new_cluster_name()}-cluster", destroy_lambda, "not-a-number"), SCHEDULE_CONTEXT)
    assert cfn_responses[-1]["Status"] == "FAILED"

def test_cfn_send_survives_http_error(monkeypatch):
    monkeypatch.setattr(scheduler, "_http", mock.MagicMock(request=mock.MagicMock(side_effect=OSError("unreachable"))))
    scheduler.cfn_send(schedule_event("Delete", "x-cluster", "arn"), SCHEDULE_CONTEXT, "SUCCESS", {}) # logged, not raised

@pytest.mark.parametrize("rule", [
    {"ScheduleExpression": "cron(0 12 * * ? *)", "State": "DISABLED"},
    {"ScheduleExpression": "rate(5 minutes)", "State": "ENABLED"},
    {"EventPattern": json.dumps({"source": ["aws.ec2"]}), "State": "ENABLED"},
    {"ScheduleExpression": "cron(0 12 * * ?)", "State": "ENABLED"},
])
def test_next_trigger_time_not_available(rule):
    name = f"rule-{uuid.uuid4().hex[:8]}"
    boto3.client("events").put_rule(Name=name, **rule)
    assert scheduler.get_next_trigger_time(name) is None

def test_next_trigger_time_unknown_rule():
    assert scheduler.get_next_trigger_time(f"rule-{uuid.uuid4().hex[:8]}") is None

# #######################
# Utilities
# #######################

def test_get_instance_by_ip():
    name = f"{new_cluster_name()}-ilb"
    ilb = launch_instances(name)[0]
    assert provisioner.get_instance_by_ip("*-ilb", ilb["PublicIpAddress"]) == name
    assert provisioner.get_instance_by_ip("*-ilb", "192.0.2.1") is None # none match

def test_get_instance_by_ip_multiple(monkeypatch):
    two = {"Reservations": [{"Instances": [{"Tags": [{"Key": "Name", "Value": "a-ilb"}]}, {"Tags": [{"Key": "Name", "Value": "b-ilb"}]}]}]}
    monkeypatch.setattr(provisioner, "ec2", mock.MagicMock(describe_instances=mock.MagicMock(return_value=two)))
    assert provisioner.get_instance_by_ip("*-ilb", "192.0.2.1") is None

def test_get_instances_by_name_error(monkeypatch):
    monkeypatch.setattr(provisioner, "ec2", mock.MagicMock(describe_instances=mock.MagicMock(side_effect=RuntimeError("unavailable"))))
    assert provisioner.get_instances_by_name("x-node") == []

def test_get_cluster_stacks_error(monkeypatch):
    monkeypatch.setattr(provisioner, "cf", mock.MagicMock(get_paginator=mock.MagicMock(side_effect=RuntimeError("unavailable"))))
    assert provisioner.get_cluster_stacks("x-cluster") == []

@pytest.mark.parametrize("claim, expected", [
    ("[member developer]",  ["member", "developer"]),
    ("member",              ["member"]),
    (None,                  []),
])
def test_parse_claim_array(claim, expected):
    assert provisioner.parse_claim_array(claim) == expected

def test_get_body():
    assert provisioner.get_body({"body": base64.b64encode(b'{"a": 1}').decode(), "isBase64Encoded": True}) == {"a": 1}
    assert provisioner.get_body({"body": '{"a": 1}'}) == {"a": 1}
    assert provisioner.get_body({}) == {}

def test_base64_request_body(cluster):
    body = base64.b64encode(json.dumps({"cluster": cluster}).encode()).decode()
    event = {"requestContext": {"authorizer": {"jwt": {"claims": {"sub": MEMBER, "org_roles": "[member]", "aud": f"[{cluster}]"}}}}, "rawPath": "/status", "body": body, "isBase64Encoded": True}
    assert provisioner.lambda_gateway(event, None)["statusCode"] == 200

def test_user_data_too_large(tmp_path):
    script = tmp_path / "big.sh"
    script.write_text("$PAYLOAD")
    rqst = {"version": "latest", "allow_anonymous": False, "is_public": False, "cluster": "c"}
    with pytest.raises(RuntimeError):
        provisioner.populate_user_data(str(script), rqst, "c", {"PAYLOAD": os.urandom(4096).hex()}) # random, so it does not compress

def test_build_user_asg_stack_name_inputs():
    assert provisioner.build_user_asg_stack_name(None, MEMBER) is None
    assert provisioner.build_user_asg_stack_name("c-cluster", None) is None
    with pytest.raises(RuntimeError):
        provisioner.build_user_asg_stack_name("not-a-cluster-stack", MEMBER)

def test_send_email_failure(monkeypatch):
    monkeypatch.setattr(provisioner, "ses", mock.MagicMock(send_email=mock.MagicMock(return_value={"ResponseMetadata": {"HTTPStatusCode": 500}})))
    assert provisioner.send_email("title", "message") is False
