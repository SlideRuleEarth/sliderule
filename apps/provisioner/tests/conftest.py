import os
import json
import pytest

# #######################
# Fake AWS
#
#   The tests run against a fake AWS (moto), never the real one.  It is started here, before
#   pytest imports any test module, because the provisioner reads its configuration and
#   creates its AWS clients when imported.
# #######################

# credentials and region for the fake AWS; set explicitly so a real profile can never be used
AWS_ENVIRONMENT = {
    "AWS_ACCESS_KEY_ID":        "testing",
    "AWS_SECRET_ACCESS_KEY":    "testing",
    "AWS_SECURITY_TOKEN":       "testing",
    "AWS_SESSION_TOKEN":        "testing",
    "AWS_DEFAULT_REGION":       "us-east-1",
}

# provisioner configuration, pointing at the resources created below
PROVISIONER_ENVIRONMENT = {
    "DOMAIN":                   "localhost",
    "STACK_NAME":               "provisioner-test",
    "PUBLIC_CLUSTER":           "sliderule",
    "PROJECT_BUCKET":           "provisioner-test-bucket",
    "PROJECT_FOLDER":           "config",
    "PROJECT_PUBLIC_BUCKET":    "provisioner-test-public-bucket",
    "SUPPORT_EMAIL":            "support@localhost",
    "ALERT_STREAM":             "provisioner-test-alerts",
    "TELEMETRY_STREAM":         "provisioner-test-telemetry",
    "CONTAINER_REGISTRY":       "123456789012.dkr.ecr.us-east-1.amazonaws.com",
    "JWT_ISSUER":               "https://login.localhost",
    "ENVIRONMENT_VERSION":      "v0.0.0-test",
    "FEDERATED_S3_ACCESS_ARN":  "arn:aws:iam::123456789012:role/provisioner-test-federated-s3-access",
}

# outputs of the provisioner's own stack, which the deploy handlers read
PROVISIONER_OUTPUTS = {
    "DestroyLambdaArn":         "arn:aws:lambda:us-east-1:123456789012:function:provisioner-test-destroy",
    "ScheduleLambdaArn":        "arn:aws:lambda:us-east-1:123456789012:function:provisioner-test-schedule",
}

# developer with a signing key in the sliderule/pubkeys secret
DEVELOPER = "github:developer-user"

_fake_aws = None
_signing_key = None # OpenSSH private key for DEVELOPER, generated at startup

def pytest_configure(config):
    global _fake_aws, _signing_key
    os.environ.update(AWS_ENVIRONMENT)
    os.environ.update(PROVISIONER_ENVIRONMENT)

    import boto3
    from moto import mock_aws
    from cryptography.hazmat.primitives import serialization
    from cryptography.hazmat.primitives.asymmetric.ed25519 import Ed25519PrivateKey
    _fake_aws = mock_aws()
    _fake_aws.start()

    # developer signing key; the public half goes where the provisioner looks it up
    key = Ed25519PrivateKey.generate()
    _signing_key = key.private_bytes(serialization.Encoding.PEM, serialization.PrivateFormat.OpenSSH, serialization.NoEncryption())
    public_key = key.public_key().public_bytes(serialization.Encoding.OpenSSH, serialization.PublicFormat.OpenSSH).decode()
    boto3.client("secretsmanager").create_secret(Name="sliderule/pubkeys", SecretString=json.dumps({DEVELOPER: public_key}))

    # sliderule secrets
    sliderule_secrets = {"alert_email": "fake@fake.com"}
    boto3.client("secretsmanager").create_secret(Name="sliderule/secrets", SecretString=json.dumps(sliderule_secrets))

    # the provisioner emails from SUPPORT_EMAIL, which SES only allows once verified
    boto3.client("ses").verify_email_identity(EmailAddress=os.environ["SUPPORT_EMAIL"])

    # the provisioner's own stack, with the outputs the deploy handlers read
    boto3.client("cloudformation").create_stack(StackName=os.environ["STACK_NAME"], TemplateBody=json.dumps({
        "Resources": {"Placeholder": {"Type": "AWS::SNS::Topic"}},
        "Outputs": {key: {"Value": value} for key, value in PROVISIONER_OUTPUTS.items()}
    }))

    # project bucket (test runner summaries)
    boto3.client("s3").create_bucket(Bucket=os.environ["PROJECT_BUCKET"])

def pytest_unconfigure(config):
    if _fake_aws is not None:
        _fake_aws.stop()

# #######################
# Fixtures
# #######################

@pytest.fixture
def developer():
    """
    Username of a developer whose public key the provisioner has
    """
    return DEVELOPER

@pytest.fixture
def signing_key():
    """
    The developer's private key (OpenSSH format)
    """
    return _signing_key

@pytest.fixture
def sliderule_home(monkeypatch, tmp_path):
    """
    A home directory holding the developer's key as ~/.sliderule_key, where the SlideRule client reads it
    """
    (tmp_path / ".sliderule_key").write_bytes(_signing_key)
    monkeypatch.setenv("HOME", str(tmp_path))
    return tmp_path
