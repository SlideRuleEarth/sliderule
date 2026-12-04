"""
Tests of the runner's request handlers against the fake AWS (moto).

Batch jobs complete immediately without running containers.  Tests marked xfail(strict=True)
demonstrate a bug: they fail once the bug is fixed, as a prompt to remove the marker.
"""

import os
import json
import time
import base64
from datetime import datetime, timezone
from unittest import mock

import boto3
import botocore.exceptions
import pytest
from cryptography.hazmat.primitives.serialization import load_ssh_private_key
from moto.core import DEFAULT_ACCOUNT_ID
from moto.ses.models import ses_backends

import runner
from conftest import MEMBER, OTHER_MEMBER, DEVELOPER

# #######################
# Globals
# #######################

STACK_NAME = os.environ["STACK_NAME"]
BUCKET = os.environ["PROJECT_PUBLIC_BUCKET"]
SCRIPT = base64.b64encode(b'print("Hello World")').decode()
ROLES = {MEMBER: "[member]", OTHER_MEMBER: "[member]", DEVELOPER: "[member developer]"}

# #######################
# Fixtures
# #######################

@pytest.fixture
def send(signing_keys):
    """
    Sends a request to the runner, signed by the user (as the SlideRule client signs it)
    """
    def send(path, body=None, username=MEMBER, roles=None, as_base64=False):
        body_raw = json.dumps(body) if body is not None else ""
        timestamp = str(int(datetime.now(timezone.utc).timestamp()))
        message = ":".join([
            base64.urlsafe_b64encode(f"slideruleearth.io{path}".encode()).decode(),
            timestamp,
            base64.urlsafe_b64encode(body_raw.encode()).decode()
        ])
        signature = load_ssh_private_key(signing_keys[username], password=None).sign(message.encode())
        return runner.lambda_gateway({
            "requestContext": {"authorizer": {"jwt": {"claims": {"sub": username, "org_roles": roles or ROLES[username]}}}},
            "headers": {"host": "slideruleearth.io", "x-sliderule-timestamp": timestamp, "x-sliderule-signature": base64.b64encode(signature).decode()},
            "rawPath": path,
            "body": base64.b64encode(body_raw.encode()).decode() if as_base64 else body_raw,
            "isBase64Encoded": as_base64
        }, None)
    return send

@pytest.fixture
def batch(monkeypatch):
    """
    The fake Batch, recording each job submission and cancellation
    """
    class RecordingBatch:
        def __init__(self):
            self.client = boto3.client("batch")
            self.submitted = []
            self.cancelled = []
        def __getattr__(self, name):
            return getattr(self.client, name)
        def submit_job(self, **kwargs):
            self.submitted.append(kwargs)
            return self.client.submit_job(**kwargs)
        def cancel_job(self, **kwargs):
            self.cancelled.append(kwargs["jobId"])
            return self.client.cancel_job(**kwargs)
    recording = RecordingBatch()
    monkeypatch.setattr(runner, "batch", recording)
    return recording

# #######################
# Helper Functions
# #######################

def submit(send, username=MEMBER, **fields):
    body = {"name": "hello_world", "script": SCRIPT, "args": ["--verbose"], "image": "sliderule-latest"} | fields
    rsps = send("/submit", body, username=username)
    assert rsps["statusCode"] == 200, rsps
    return json.loads(rsps["body"])

def wait_for(job_id, status="SUCCEEDED", timeout=15):
    deadline = time.time() + timeout
    while time.time() < deadline:
        jobs = boto3.client("batch").describe_jobs(jobs=[job_id])["jobs"]
        if jobs and jobs[0]["status"] == status:
            return jobs[0]
        time.sleep(0.2)
    raise TimeoutError(f"job {job_id} did not reach {status}")

def s3_text(url):
    key = url.removeprefix(f"s3://{BUCKET}/")
    return boto3.client("s3").get_object(Bucket=BUCKET, Key=key)["Body"].read().decode()

def sent_emails():
    return ses_backends[DEFAULT_ACCOUNT_ID][os.environ["AWS_DEFAULT_REGION"]].sent_messages

# #######################
# Submit
# #######################

def test_submit_job(send, batch):
    state = submit(send, args=["--verbose"])
    submitted = batch.submitted[-1]
    assert (submitted["jobName"], submitted["jobQueue"], submitted["jobDefinition"]) == ("hello_world", f"{STACK_NAME}-default-job-queue", f"{STACK_NAME}-sliderule-latest-job-definition")
    assert submitted["tags"] == {"user": MEMBER, "stack": STACK_NAME}
    assert "arrayProperties" not in submitted and submitted["containerOverrides"] == {}
    # the job's files
    run_url = state["run_url"]
    assert run_url.startswith(f"s3://{BUCKET}/{STACK_NAME}/run-github_member_us-hello_world-")
    assert submitted["parameters"] == {"script": f"{run_url}/script", "args": f"{run_url}/args.json", "output": run_url}
    assert s3_text(f"{run_url}/script") == 'print("Hello World")'
    assert s3_text(f"{run_url}/args.json") == "--verbose"
    receipt = json.loads(s3_text(f"{run_url}/receipt.json"))
    assert (receipt["name"], receipt["username"], receipt["environment"]) == ("hello_world", MEMBER, os.environ["ENVIRONMENT_VERSION"])
    assert wait_for(state["job_id"])["jobName"] == "hello_world"
    assert sent_emails()[-1].subject == f"SlideRule Job Submission (@{MEMBER} hello_world)"

def test_submit_array_job(send, batch):
    state = submit(send, args=["a", "b", "c"], queue="urgent")
    submitted = batch.submitted[-1]
    assert submitted["arrayProperties"] == {"size": 3} and submitted["jobQueue"] == f"{STACK_NAME}-urgent-job-queue"
    assert json.loads(s3_text(f"{state['run_url']}/args.json")) == ["a", "b", "c"]

def test_submit_string_args(send):
    state = submit(send, args="  --one --two  ")
    assert s3_text(f"{state['run_url']}/args.json") == "--one --two"

def test_submit_resources(send, batch):
    submit(send, vcpus=4, memory=8000)
    assert batch.submitted[-1]["containerOverrides"] == {"resourceRequirements": [{"type": "VCPU", "value": "4"}, {"type": "MEMORY", "value": "8000"}]}

def test_submit_image_with_colon(send, batch):
    submit(send, image="pysr:unstable")
    assert batch.submitted[-1]["jobDefinition"] == f"{STACK_NAME}-pysr-unstable-job-definition"

def test_submit_secrets(send, batch):
    before = int(time.time())
    submit(send, secrets={"EARTHDATA_TOKEN": "abc123"})
    secret_key = batch.submitted[-1]["parameters"]["secret_key"]
    item = boto3.resource("dynamodb").Table(os.environ["SECRETS_TABLE"]).get_item(Key={"id": secret_key})["Item"]
    assert json.loads(item["value"]) == {"EARTHDATA_TOKEN": "abc123"}
    assert before + 72 * 3600 <= item["ttl"] <= int(time.time()) + 72 * 3600
    assert "abc123" not in json.dumps(batch.submitted[-1]) # only the key travels with the job

@pytest.mark.parametrize("fields, message", [
    ({"image": None},                       "Invalid image specified"),
    ({"image": "ubuntu-latest"},            "Invalid image provided"),
    ({"name": 5},                           "Invalid name supplied"),
    ({"name": "-starts-with-dash"},         "Invalid name supplied"),
    ({"script": ""},                        "Empty script provided"),
    ({"args": {"not": "a list"}},           "Invalid arguments type"),
    ({"args": []},                          "Argument array cannot be empty"),
    ({"args": ["x"] * 10001},               "Argument array size too large"),
    ({"vcpus": 0},                          "Invalid vCPUs provided"),
    ({"vcpus": 9},                          "Invalid vCPUs provided"),
    ({"vcpus": "4"},                        "Invalid vCPUs provided"),
    ({"memory": 3999},                      "Invalid memory provided"),
    ({"memory": 131073},                    "Invalid memory provided"),
])
def test_submit_rejected(send, batch, fields, message):
    body = {"name": "hello_world", "script": SCRIPT, "args": ["--verbose"], "image": "sliderule-latest"} | fields
    rsps = send("/submit", body)
    assert rsps["statusCode"] == 400
    assert message in json.loads(rsps["body"])["error_description"]
    assert batch.submitted == []

def test_submit_invalid_queue(send, batch):
    rsps = send("/submit", {"name": "hello_world", "script": SCRIPT, "args": ["x"], "image": "sliderule-latest", "queue": "fastest"})
    assert rsps["statusCode"] == 400 and batch.submitted == []

def test_submit_base64_body(send):
    body = {"name": "hello_world", "script": SCRIPT, "args": ["x"], "image": "sliderule-latest"}
    assert send("/submit", body, as_base64=True)["statusCode"] == 200

# #######################
# Job Report
# #######################

def test_report_jobs(send):
    job_id = submit(send)["job_id"]
    wait_for(job_id)
    report = json.loads(send("/report/jobs", {"job_list": [job_id, "unknown-job"]})["body"])
    assert list(report) == [job_id]
    assert report[job_id]["status"] == "SUCCEEDED"
    assert report[job_id]["args"].endswith("/args.json")
    datetime.strptime(report[job_id]["createdAt"], "%Y-%m-%d %H:%M:%S")

def test_report_jobs_only_own(send):
    job_id = submit(send, username=OTHER_MEMBER)["job_id"]
    assert json.loads(send("/report/jobs", {"job_list": [job_id]}, username=MEMBER)["body"]) == {}
    assert job_id in json.loads(send("/report/jobs", {"job_list": [job_id]}, username=DEVELOPER)["body"]) # developers see all

def test_report_array_child_owned_through_parent(send):
    parent = submit(send, args=["a", "b"])["job_id"]
    wait_for(parent)
    child = f"{parent}:1"
    assert child in json.loads(send("/report/jobs", {"job_list": [child]})["body"])
    assert json.loads(send("/report/jobs", {"job_list": [child]}, username=OTHER_MEMBER)["body"]) == {}

# #######################
# Queue Report
# #######################

def test_report_queue_single_job(send):
    job_id = submit(send)["job_id"]
    wait_for(job_id)
    report = json.loads(send("/report/queue", {"job_id": job_id, "job_state": ["RUNNING", "SUCCEEDED"]})["body"])
    assert report == {"report": {"RUNNING": 0, "SUCCEEDED": 1}}

def test_report_queue_array_job(send):
    parent = submit(send, args=["a", "b", "c"])["job_id"]
    wait_for(parent)
    report = json.loads(send("/report/queue", {"job_id": parent, "job_state": "SUCCEEDED"})["body"]) # a single state as a string
    assert report == {"report": {"SUCCEEDED": 3}}

def test_report_queue_not_owned(send):
    job_id = submit(send, username=OTHER_MEMBER)["job_id"]
    wait_for(job_id)
    report = json.loads(send("/report/queue", {"job_id": job_id, "job_state": ["SUCCEEDED"]})["body"])
    assert report == {"report": {"SUCCEEDED": 0}}

@pytest.mark.parametrize("body", [
    {"job_id": "x", "job_state": ["FINISHED"]},
    {"job_id": "x", "job_state": [1]},
    {"job_id": "x", "job_state": 1},
    {"job_state": ["SUCCEEDED"]},
])
def test_report_queue_rejected(send, body):
    assert send("/report/queue", body)["statusCode"] == 400

@pytest.mark.xfail(strict=True, reason="BUG: a verbose queue report of a single (non-array) job reads job['arrayProperties']['index'], which single jobs do not have, so it fails with a 500")
def test_report_queue_verbose_single_job(send):
    job_id = submit(send)["job_id"]
    wait_for(job_id)
    rsps = send("/report/queue", {"job_id": job_id, "job_state": ["SUCCEEDED"], "verbose": True})
    assert rsps["statusCode"] == 200, rsps["body"]

# #######################
# Cancel
# #######################

def test_cancel_own_jobs(send, batch):
    mine = submit(send)["job_id"]
    theirs = submit(send, username=OTHER_MEMBER)["job_id"]
    rsps = send("/cancel", {"job_list": [mine, theirs]})
    assert rsps["statusCode"] == 200
    assert json.loads(rsps["body"]) == [mine] and batch.cancelled == [mine] # only the user's own job

def test_cancel_all_developers_only(send, batch):
    assert send("/cancel", {"queue": "background"})["statusCode"] == 400
    assert batch.cancelled == []

def test_cancel_all(send, batch, monkeypatch):
    waiting = {"jobSummaryList": [{"jobId": "job-1", "status": "RUNNABLE"}, {"jobId": "job-2", "status": "RUNNABLE"}]}
    monkeypatch.setattr(batch, "list_jobs", mock.MagicMock(side_effect=lambda **kwargs: waiting if kwargs["jobStatus"] == "RUNNABLE" else {"jobSummaryList": []}))
    monkeypatch.setattr(batch.client, "cancel_job", mock.MagicMock()) # jobs in moto finish too fast to still be waiting
    rsps = send("/cancel", {"queue": "background"}, username=DEVELOPER)
    assert sorted(json.loads(rsps["body"])) == ["job-1", "job-2"]
    assert all(call.kwargs["jobQueue"] == f"{STACK_NAME}-background-job-queue" for call in batch.list_jobs.call_args_list)

# #######################
# Logs
# #######################

def test_logs(send):
    job = wait_for(submit(send)["job_id"])
    stream = job["container"]["logStreamName"]
    logs = boto3.client("logs")
    group = f"/aws/batch/{STACK_NAME}"
    try:
        logs.create_log_stream(logGroupName=group, logStreamName=stream)
    except logs.exceptions.ResourceAlreadyExistsException:
        pass
    now = int(time.time() * 1000)
    logs.put_log_events(logGroupName=group, logStreamName=stream, logEvents=[{"timestamp": now + i, "message": f"line {i}"} for i in range(3)])
    rsps = send("/logs", {"job_id": job["jobId"]})
    assert rsps["statusCode"] == 200
    assert json.loads(rsps["body"])[-3:] == ["line 0", "line 1", "line 2"]

def test_logs_not_owned(send):
    job = wait_for(submit(send, username=OTHER_MEMBER)["job_id"])
    rsps = send("/logs", {"job_id": job["jobId"]})
    assert rsps["statusCode"] == 400 and "Job not found" in json.loads(rsps["body"])["error_description"]

def test_logs_job_not_started(send, monkeypatch):
    waiting = {"jobId": "job-1", "status": "RUNNABLE", "container": {}, "tags": {"user": MEMBER}} # no log stream until the job starts
    monkeypatch.setattr(runner, "describe_jobs", mock.MagicMock(return_value=[waiting]))
    rsps = send("/logs", {"job_id": "job-1"})
    assert rsps["statusCode"] == 400 and "Logs not found" in json.loads(rsps["body"])["error_description"]

@pytest.mark.xfail(strict=True, reason="BUG: logs for a job whose log stream no longer exists (e.g. expired by the log group's retention) fail with a 500 instead of a 400")
def test_logs_stream_gone(send):
    job = wait_for(submit(send)["job_id"]) # its log stream was never written, as if expired
    assert send("/logs", {"job_id": job["jobId"]})["statusCode"] == 400

@pytest.mark.xfail(strict=True, reason="BUG: a logs request without a job_id passes None to Batch and fails with a 500 instead of a 400")
def test_logs_without_job_id(send):
    assert send("/logs", {})["statusCode"] == 400

# #######################
# Gateway
# #######################

def test_invalid_signature(signing_keys, send):
    rsps = send("/report/jobs", {"job_list": []}, username=OTHER_MEMBER)
    assert rsps["statusCode"] == 200
    event_claims = {"sub": MEMBER, "org_roles": "[member]"}
    forged = runner.lambda_gateway({
        "requestContext": {"authorizer": {"jwt": {"claims": event_claims}}},
        "headers": {"host": "slideruleearth.io", "x-sliderule-timestamp": str(int(time.time())), "x-sliderule-signature": base64.b64encode(b"x" * 64).decode()},
        "rawPath": "/report/jobs", "body": json.dumps({"job_list": []})
    }, None)
    assert forged["statusCode"] == 403

def test_unhandled_error_is_500(send, monkeypatch):
    monkeypatch.setattr(runner, "report_jobs_handler", mock.MagicMock(side_effect=RuntimeError("boom")))
    # RuntimeError (not ValidationError) is unhandled
    assert send("/report/jobs", {"job_list": []})["statusCode"] == 500

@pytest.mark.xfail(strict=True, reason="BUG: a request whose JSON body is not an object (e.g. a list) fails with a 500 instead of a 400")
def test_non_object_body(send):
    assert send("/report/jobs", ["job-1"])["statusCode"] == 400

def test_send_email_failures_are_logged(monkeypatch):
    monkeypatch.setattr(runner, "ses", mock.MagicMock(send_email=mock.MagicMock(return_value={"ResponseMetadata": {"HTTPStatusCode": 500}})))
    runner.send_email("title", "message") # does not raise
    monkeypatch.setattr(runner, "ses", mock.MagicMock(send_email=mock.MagicMock(side_effect=RuntimeError("unavailable"))))
    runner.send_email("title", "message")

@pytest.mark.parametrize("claim, expected", [
    ("[member developer]",  ["member", "developer"]),
    ("member",              ["member"]),
    (None,                  []),
])
def test_parse_claim_array(claim, expected):
    assert runner.parse_claim_array(claim) == expected
