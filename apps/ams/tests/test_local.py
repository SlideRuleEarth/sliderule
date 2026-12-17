import json
import threading
import boto3
import botocore
import pytest
import local

# #######################
# Fixtures
#
#   The server runs in a background thread of the test process (where conftest has already
#   pointed the lambda functions at the local databases), and is called through the aws sdk,
#   as the SlideRule server calls the deployed functions.
# #######################

@pytest.fixture(scope="module")
def server():
    server = local.make_server("127.0.0.1", 0) # any free port
    thread = threading.Thread(target=server.serve_forever, daemon=True)
    thread.start()
    yield f'http://127.0.0.1:{server.server_port}'
    server.shutdown()
    server.server_close()

@pytest.fixture(scope="module")
def client(server):
    config = botocore.config.Config(retries={"max_attempts": 1})
    return boto3.client("lambda", endpoint_url=server, region_name="us-west-2", aws_access_key_id="local", aws_secret_access_key="local", config=config)

def invoke(client, name, event):
    response = client.invoke(FunctionName=name, Payload=json.dumps(event))
    return response, json.loads(response["Payload"].read())

# #######################
# Tests
# #######################

@pytest.mark.parametrize("function", local.FUNCTIONS)
def test_every_function(client, function):
    # an unknown action gets an error from each function, which shows its handler was reached
    response, payload = invoke(client, f'ams-slideruleearth-{function}', {"action": "unknown"})
    assert response["StatusCode"] == 200
    assert "FunctionError" not in response
    assert payload["error"] == "unhandled exception"
    assert "meta" in payload

def test_query(client):
    response, payload = invoke(client, "ams-slideruleearth-atl24", {"action": "granule", "name": "ATL24_20181014001920_02350103_007_01_003_01.h5"})
    assert response["StatusCode"] == 200
    assert response["ExecutedVersion"] == "$LATEST"
    assert payload["result"]["gt3r"]["bathy_photons"] == 21

def test_namespace_ignored(client):
    _, payload = invoke(client, "ams-localhost-atl24", {"action": "granule", "name": "ATL24_20181014001920_02350103_007_01_003_01.h5"})
    assert "gt3r" in payload["result"]

def test_search_mask(client):
    _, payload = invoke(client, "ams-slideruleearth-casals1b", {"action": "search_mask"})
    assert json.loads(payload["result"])["type"] == "FeatureCollection"

def test_unknown_function(client):
    with pytest.raises(client.exceptions.ResourceNotFoundException):
        invoke(client, "ams-slideruleearth-unknown", {"action": "query"})

def test_invalid_json(client):
    with pytest.raises(client.exceptions.InvalidRequestContentException):
        client.invoke(FunctionName="ams-slideruleearth-atl24", Payload=b'{not json')

def test_unsupported_invocation_type(client):
    with pytest.raises(client.exceptions.InvalidParameterValueException):
        client.invoke(FunctionName="ams-slideruleearth-atl24", InvocationType="Event", Payload=b'{}')

def test_function_error(client, monkeypatch):
    # an exception that escapes the handler is reported as a function error, as lambda does
    import atl24
    def lambda_main(event, context):
        raise RuntimeError("handler failed")
    monkeypatch.setattr(atl24, "lambda_main", lambda_main)
    response, payload = invoke(client, "ams-slideruleearth-atl24", {"action": "info"})
    assert response["StatusCode"] == 200
    assert response["FunctionError"] == "Unhandled"
    assert payload["errorMessage"] == "handler failed"
    assert payload["errorType"] == "RuntimeError"

def test_unserializable_result(client, monkeypatch):
    import atl24
    monkeypatch.setattr(atl24, "lambda_main", lambda event, context: {"result": object()})
    response, payload = invoke(client, "ams-slideruleearth-atl24", {"action": "info"})
    assert response["FunctionError"] == "Unhandled"
    assert payload["errorType"] == "Runtime.MarshalError"

def test_concurrent_connections(server, client):
    # a second client is served while the first holds its connection open
    other = boto3.client("lambda", endpoint_url=server, region_name="us-west-2", aws_access_key_id="local", aws_secret_access_key="local")
    for c in [client, other, client]:
        _, payload = invoke(c, "ams-slideruleearth-atl03", {"action": "query", "granule": "ATL03_20181014113520_02420106_007_01.h5"})
        assert "gt1l" in payload["result"]
