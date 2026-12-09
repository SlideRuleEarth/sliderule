import os
import json
import pytest

# #######################
# Fake AWS
#
#   The tests run against a fake AWS (moto), never the real one.  It is started here, before
#   pytest imports any test module, because the runner reads its configuration and creates
#   its AWS clients when imported.
# #######################

# credentials and region for the fake AWS; set explicitly so a real profile can never be used
AWS_ENVIRONMENT = {
    "AWS_ACCESS_KEY_ID":        "testing",
    "AWS_SECRET_ACCESS_KEY":    "testing",
    "AWS_SECURITY_TOKEN":       "testing",
    "AWS_SESSION_TOKEN":        "testing",
    "AWS_DEFAULT_REGION":       "us-east-1",
}

# runner configuration, pointing at the resources created below
RUNNER_ENVIRONMENT = {
    "DOMAIN":                   "localhost",
    "STACK_NAME":               "runner-test",
    "ENVIRONMENT_VERSION":      "unknown",
    "PROJECT_PUBLIC_BUCKET":    "runner-test-public-bucket",
    "SECRETS_TABLE":            "runner-test-secrets",
    "SUPPORT_EMAIL":            "support@localhost",
    "IMAGE_TAGS":               "sliderule-latest,sliderule-unstable,sliderule-atl24,pysr-latest,pysr-unstable",
}

# users with signing keys in the sliderule/pubkeys secret (the runner checks signatures on every request)
MEMBER = "github:member-user"
OTHER_MEMBER = "github:other-member"
DEVELOPER = "github:developer-user"

# job queues and images the runner submits to (see runner.yml)
JOB_QUEUES = ["urgent", "default", "background"]

_fake_aws = None
_signing_keys = {} # username -> OpenSSH private key, generated at startup

def pytest_configure(config):
    global _fake_aws
    os.environ.update(AWS_ENVIRONMENT)
    os.environ.update(RUNNER_ENVIRONMENT)

    import boto3
    from moto import mock_aws
    from cryptography.hazmat.primitives import serialization
    from cryptography.hazmat.primitives.asymmetric.ed25519 import Ed25519PrivateKey
    _fake_aws = mock_aws(config={"batch": {"use_docker": False}}) # jobs complete without running containers
    _fake_aws.start()

    # signing keys; the public halves go where the runner looks them up
    public_keys = {}
    for username in [MEMBER, OTHER_MEMBER, DEVELOPER]:
        key = Ed25519PrivateKey.generate()
        _signing_keys[username] = key.private_bytes(serialization.Encoding.PEM, serialization.PrivateFormat.OpenSSH, serialization.NoEncryption())
        public_keys[username] = key.public_key().public_bytes(serialization.Encoding.OpenSSH, serialization.PublicFormat.OpenSSH).decode()
    boto3.client("secretsmanager").create_secret(Name="sliderule/pubkeys", SecretString=json.dumps(public_keys))

    # sliderule secrets
    sliderule_secrets = {"alert_email": "fake@fake.com"}
    boto3.client("secretsmanager").create_secret(Name="sliderule/secrets", SecretString=json.dumps(sliderule_secrets))

    # batch: a compute environment, the job queues, and a job definition per image (named as runner.yml names them)
    batch = boto3.client("batch")
    role = boto3.client("iam").create_role(RoleName="runner-test-batch", AssumeRolePolicyDocument="{}")["Role"]["Arn"]
    compute = batch.create_compute_environment(computeEnvironmentName="runner-test-compute", type="UNMANAGED", state="ENABLED", serviceRole=role)["computeEnvironmentArn"]
    stack_name = os.environ["STACK_NAME"]
    for queue in JOB_QUEUES:
        batch.create_job_queue(jobQueueName=f"{stack_name}-{queue}-job-queue", state="ENABLED", priority=1, computeEnvironmentOrder=[{"order": 1, "computeEnvironment": compute}])
    for image in os.environ["IMAGE_TAGS"].split(","):
        batch.register_job_definition(jobDefinitionName=f"{stack_name}-{image}-job-definition", type="container", containerProperties={"image": image, "vcpus": 1, "memory": 4000, "command": ["true"]})
    boto3.client("logs").create_log_group(logGroupName=f"/aws/batch/{stack_name}")

    # bucket for job scripts and results, and the table for job secrets (same key schema as runner.yml)
    boto3.client("s3").create_bucket(Bucket=os.environ["PROJECT_PUBLIC_BUCKET"])
    boto3.client("dynamodb").create_table(
        TableName=os.environ["SECRETS_TABLE"],
        KeySchema=[{"AttributeName": "id", "KeyType": "HASH"}],
        AttributeDefinitions=[{"AttributeName": "id", "AttributeType": "S"}],
        BillingMode="PAY_PER_REQUEST"
    )

    # the runner emails from SUPPORT_EMAIL, which SES only allows once verified
    boto3.client("ses").verify_email_identity(EmailAddress=os.environ["SUPPORT_EMAIL"])

def pytest_unconfigure(config):
    if _fake_aws is not None:
        _fake_aws.stop()

# #######################
# Fixtures
# #######################

@pytest.fixture
def member():
    """
    Username of a member whose public key the runner has
    """
    return MEMBER

@pytest.fixture
def signing_keys():
    """
    Private keys (OpenSSH format) of the users the runner has public keys for
    """
    return dict(_signing_keys)

@pytest.fixture
def sliderule_home(monkeypatch, tmp_path):
    """
    A home directory holding the member's key as ~/.sliderule_key, where the SlideRule client reads it
    """
    (tmp_path / ".sliderule_key").write_bytes(_signing_keys[MEMBER])
    monkeypatch.setenv("HOME", str(tmp_path))
    return tmp_path
