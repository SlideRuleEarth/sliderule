import os
import json
import pytest

# #######################
# Fake AWS
#
#   The tests run against a fake AWS (moto), never the real one.  It is started here, before
#   pytest imports any test module, because the authenticator reads its configuration when
#   imported and the test modules make requests (e.g. register a client) when imported.
# #######################

# credentials and region for the fake AWS; set explicitly so a real profile can never be used
AWS_ENVIRONMENT = {
    "AWS_ACCESS_KEY_ID":        "testing",
    "AWS_SECRET_ACCESS_KEY":    "testing",
    "AWS_SECURITY_TOKEN":       "testing",
    "AWS_SESSION_TOKEN":        "testing",
    "AWS_DEFAULT_REGION":       "us-east-1",
}

# authenticator configuration, pointing at the resources created below
AUTHENTICATOR_ENVIRONMENT = {
    "DOMAIN":                       "localhost",
    "AUTHENTICATOR_HOSTNAME":       "localhost",
    "TRUSTED_REDIRECT_HOSTS":       "localhost",
    "SESSION_TABLE":                "authenticator-test-store",
    "PROJECT_BUCKET":               "authenticator-test-bucket",
    "USERS_FILENAME":               "config/users.json",
    "GITHUB_CLIENT_SECRET_NAME":    "localhost/github-oauth-client",
    "EDL_CLIENT_SECRET_NAME":       "localhost/edl-oauth-client",
    "HMAC_SIGNING_KEY_ARN":         "localhost/oauth-hmac-key",
    # JWT_SIGNING_KEY_ARN is set once the signing key exists
}

# GitHub account the affiliate test logs in as, and the users file that gives it the affiliate role
AFFILIATE_LOGIN = "affiliate-user"
USERS = {
    f"github:{AFFILIATE_LOGIN}": {"active": True, "org_roles": ["affiliate"], "clusters": []}
}

_fake_aws = None

def pytest_configure(config):
    global _fake_aws
    os.environ.update(AWS_ENVIRONMENT)
    os.environ.update(AUTHENTICATOR_ENVIRONMENT)

    import boto3
    from moto import mock_aws
    _fake_aws = mock_aws()
    _fake_aws.start()

    # session table (same key schema as authenticator.yml)
    boto3.client("dynamodb").create_table(
        TableName=os.environ["SESSION_TABLE"],
        KeySchema=[{"AttributeName": "id", "KeyType": "HASH"}],
        AttributeDefinitions=[{"AttributeName": "id", "AttributeType": "S"}],
        BillingMode="PAY_PER_REQUEST"
    )

    # JWT signing key (RS256)
    key = boto3.client("kms").create_key(KeySpec="RSA_2048", KeyUsage="SIGN_VERIFY")
    os.environ["JWT_SIGNING_KEY_ARN"] = key["KeyMetadata"]["Arn"]

    # secrets (the HMAC key is a raw string, as authenticator.yml generates it)
    secrets = boto3.client("secretsmanager")
    secrets.create_secret(Name=os.environ["GITHUB_CLIENT_SECRET_NAME"], SecretString=json.dumps({"id": "test-github-client-id", "secret": "test-github-client-secret"}))
    secrets.create_secret(Name=os.environ["EDL_CLIENT_SECRET_NAME"], SecretString=json.dumps({"id": "test-edl-client-id", "secret": "test-edl-client-password"}))
    secrets.create_secret(Name=os.environ["HMAC_SIGNING_KEY_ARN"], SecretString="test-hmac-signing-key")

    # users file
    s3 = boto3.client("s3")
    s3.create_bucket(Bucket=os.environ["PROJECT_BUCKET"])
    s3.put_object(Bucket=os.environ["PROJECT_BUCKET"], Key=os.environ["USERS_FILENAME"], Body=json.dumps(USERS))

def pytest_unconfigure(config):
    if _fake_aws is not None:
        _fake_aws.stop()

# #######################
# Fake GitHub
# #######################

@pytest.fixture
def fake_github(monkeypatch):
    """
    Answers the authenticator's calls to GitHub in place of a stub server
    """
    import github_oauth # imported here, not at the top: authenticator reads its environment when imported
    from oauth_helpers import FakeGitHub
    github = FakeGitHub(github_oauth)
    monkeypatch.setattr(github_oauth.requests, "post", github.post)
    monkeypatch.setattr(github_oauth.requests, "get", github.get)
    return github
