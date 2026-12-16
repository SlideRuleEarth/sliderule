import json
import base64
import types
import pytest
from decimal import Decimal
import gateway
import validation

# #######################
# Mocks
#
#   The gateway's aws clients are replaced: the jobs table is held in memory, and invoking
#   the lambda only records the invocation, which a test runs by passing its payload back to
#   the handler (as the lambda service would). The gateway apis are replaced as well, so no
#   database is generated.
# #######################

class MockTable:
    """In-memory dynamodb table keyed by id; scans read page_size items at a time, as dynamodb pages do"""
    def __init__(self, page_size=2):
        self.items = {}
        self.page_size = page_size
        self.scans = 0
    def put_item(self, Item):
        # dynamodb returns every number as a Decimal
        self.items[Item["id"]] = {k: Decimal(v) if isinstance(v, (int, float)) else v for k, v in Item.items()}
    def get_item(self, Key):
        item = self.items.get(Key["id"])
        return {"Item": dict(item)} if item is not None else {}
    def scan(self, FilterExpression, ExclusiveStartKey=None):
        self.scans += 1
        ids = list(self.items)
        start = ids.index(ExclusiveStartKey["id"]) + 1 if ExclusiveStartKey else 0
        page = ids[start:start + self.page_size]
        expression = FilterExpression.get_expression()
        assert expression["operator"] == "IN", expression # the only filter the gateway uses
        attribute, values = expression["values"]
        response = {"Items": [dict(self.items[i]) for i in page if self.items[i].get(attribute.name) in values]}
        if start + self.page_size < len(ids):
            response["LastEvaluatedKey"] = {"id": page[-1]}
        return response

class MockLambda:
    """Records each invocation instead of making it"""
    def __init__(self):
        self.invocations = []
    def invoke(self, **kwargs):
        self.invocations.append(kwargs)

CONTEXT = types.SimpleNamespace(
    function_name="ams-test-gateway",
    aws_request_id="00000000-0000-0000-0000-000000000000",
    log_stream_name="2026/12/15/[$LATEST]0123456789abcdef"
)

# results in the form returned by each gateway api
RESULTS = {
    "build_manifest": {"atl24r3": "s3://bucket/folder/ams/atl24r3-2026-12-15-00-00-00.db"},
    "generate_3dep": {"release": "v1.0.0", "db": "s3://bucket/folder/ams/3dep-2026-12-15-00-00-00.db"},
    "generate_atl03": {"source": "s3://bucket/folder/ams/atl03.csv", "db": "s3://bucket/folder/ams/atl03r7-2026-12-15-00-00-00.db"},
    "generate_atl13": {
        "source": {
            "shapefile": "s3://bucket/folder/ams/mask.shp",
            "mappings": "s3://bucket/folder/ams/mappings.json",
            "granules": "s3://bucket/folder/ams/granules.csv"
        },
        "db": "s3://bucket/folder/ams/atl13r7-2026-12-15-00-00-00.db"
    },
    "generate_atl24": {"source": "s3://bucket/folder/ams/atl24.csv.gz", "db": "s3://bucket/folder/ams/atl24r3-2026-12-15-00-00-00.db"},
    "generate_casals1b": {"source": "s3://bucket/folder/ams/casals1b.csv", "db": "s3://bucket/folder/ams/casals1b-2026-12-15-00-00-00.db"},
    "generate_is2gt": {"source": "s3://bucket/folder/ams/is2gt.csv", "db": "s3://bucket/folder/ams/is2gt-2026-12-15-00-00-00.db"},
}

# requests accepted by each gateway api
REQUESTS = {
    "build_manifest": None,
    "generate_3dep": None,
    "generate_atl03": {"csv_file": "atl03.csv"},
    "generate_atl13": {"shapefile": "mask.shp", "mappings": "mappings.json", "granules": "granules.csv"},
    "generate_atl24": {"csv_file": "atl24.csv.gz"},
    "generate_casals1b": {"csv_file": "casals1b.csv"},
    "generate_is2gt": {"csv_file": "is2gt.csv"},
}

# #######################
# Fixtures
# #######################

@pytest.fixture
def jobs(monkeypatch):
    table = MockTable()
    monkeypatch.setattr(gateway, "_jobs", table)
    return table

@pytest.fixture
def manifest(monkeypatch):
    """Replace the manifest with an in-memory one; read_manifest raises on a missing entry, as ams.read_manifest does"""
    entries = {}
    def read_manifest(key):
        if key not in entries:
            raise RuntimeError(f"Missing {key}")
        return entries[key]
    monkeypatch.setattr(gateway, "read_manifest", read_manifest)
    return entries

@pytest.fixture
def invocations(monkeypatch):
    client = MockLambda()
    monkeypatch.setattr(gateway, "_lambda", client)
    return client.invocations

@pytest.fixture
def apis(monkeypatch):
    """Replace each gateway api with one that records its request and returns its result from RESULTS"""
    requests = {}
    for action in gateway.GATEWAY_APIS:
        def api(request, action=action):
            requests[action] = request
            return RESULTS[action]
        monkeypatch.setitem(gateway.GATEWAY_APIS, action, api)
    return requests

@pytest.fixture
def call(jobs, invocations):
    """
    Make a request to a gateway api through the handler, as api gateway would, validating the
    request and response against the openapi spec; returns the status code and decoded body
    """
    def _call(api, body=None, raw=None, base64_encoded=False, validate_request=True):
        if raw is None and body is not None:
            raw = json.dumps(body)
        if raw is not None and base64_encoded:
            raw = base64.b64encode(raw.encode()).decode()
        event = {"pathParameters": {"proxy": api}, "body": raw, "isBase64Encoded": base64_encoded}
        response = validation.validate_gateway(gateway.lambda_main, validate_request)(event, CONTEXT)
        return response["statusCode"], json.loads(response["body"])
    return _call

def run(invocation):
    """Run the asynchronous invocation made by the gateway, as the lambda service would"""
    assert invocation["InvocationType"] == "Event"
    assert gateway.lambda_main(json.loads(invocation["Payload"]), CONTEXT) is None

# #######################
# Tests
# #######################

@pytest.mark.parametrize("action", sorted(REQUESTS))
def test_start_job(call, jobs, invocations, action):
    status, body = call(action, REQUESTS[action])
    assert status == 202
    assert body["status"] == "pending"
    job = jobs.items[body["job_id"]]
    assert job["action"] == action
    assert job["status"] == "pending"
    assert len(invocations) == 1
    assert invocations[0]["FunctionName"] == CONTEXT.function_name
    assert json.loads(invocations[0]["Payload"]) == {
        "async_action": action,
        "job_id": body["job_id"],
        "request": REQUESTS[action] or {}
    }

def test_every_api_tested():
    assert sorted(REQUESTS) == sorted(gateway.GATEWAY_APIS)

@pytest.mark.parametrize("action", sorted(REQUESTS))
def test_job_complete(call, invocations, apis, action):
    _, body = call(action, REQUESTS[action])
    job_id = body["job_id"]
    run(invocations[0])
    assert apis[action] == (REQUESTS[action] or {})
    status, job = call("status", {"job_id": job_id})
    assert status == 200
    assert job["id"] == job_id
    assert job["action"] == action
    assert job["status"] == "complete"
    assert job["result"] == RESULTS[action]
    assert job["lambda"] == CONTEXT.function_name
    assert job["request_id"] == CONTEXT.aws_request_id
    assert job["log_stream"] == CONTEXT.log_stream_name
    assert "ttl" not in job

def test_job_error(call, invocations, monkeypatch):
    def api(request):
        raise RuntimeError("generation failed")
    monkeypatch.setitem(gateway.GATEWAY_APIS, "generate_atl24", api)
    _, body = call("generate_atl24", REQUESTS["generate_atl24"])
    run(invocations[0])
    status, job = call("status", {"job_id": body["job_id"]})
    assert status == 200
    assert job["status"] == "error"
    assert job["error"] == "generation failed"
    assert job["lambda"] == CONTEXT.function_name
    assert "result" not in job

def test_job_running(call, jobs, invocations, monkeypatch):
    # the record is checked from inside the api, while the job is running
    seen = {}
    def api(request):
        seen.update(call("status", {"job_id": job_id})[1])
        return RESULTS["generate_is2gt"]
    monkeypatch.setitem(gateway.GATEWAY_APIS, "generate_is2gt", api)
    _, body = call("generate_is2gt", REQUESTS["generate_is2gt"])
    job_id = body["job_id"]
    run(invocations[0])
    assert seen["status"] == "running"
    assert seen["request_id"] == CONTEXT.aws_request_id
    assert "result" not in seen

def test_status_unknown_job(call):
    status, body = call("status", {"job_id": "00000000-0000-0000-0000-000000000000"})
    assert status == 404
    assert body["error"] == "not_found"

def test_status_missing_job_id(call):
    status, body = call("status", {}, validate_request=False)
    assert status == 500
    assert body["error"] == "internal_error"

def test_jobs(call, jobs, invocations, apis, monkeypatch):
    # one job of each status, with more jobs than fit in a page of the scan
    started = []
    for action in ["generate_atl03", "generate_atl24", "generate_is2gt", "generate_casals1b"]:
        started.append(call(action, REQUESTS[action])[1]["job_id"])
    run(invocations[0]) # complete
    monkeypatch.setitem(gateway.GATEWAY_APIS, "generate_atl24", lambda request: 1 / 0)
    run(invocations[1]) # error
    jobs.put_item(dict(jobs.items[started[2]], status="running", updated="2000-01-01T00:00:00+00:00")) # running, and the oldest
    status, body = call("jobs")
    assert status == 200
    assert [job["id"] for job in body["jobs"]] == [started[2], started[3]]
    assert [job["status"] for job in body["jobs"]] == ["running", "pending"]
    assert all("ttl" not in job for job in body["jobs"])
    assert jobs.scans > 1

def test_jobs_none(call):
    status, body = call("jobs", {})
    assert status == 200
    assert body == {"jobs": []}

def test_info(call, manifest):
    # every catalog product is listed, including one with no manifest entry
    for product in gateway.CATALOG:
        if product != "3dep":
            manifest[product] = f"s3://bucket/folder/ams/{product}-2026-12-15-00-00-00.db"
    status, body = call("info")
    assert status == 200
    assert body["environment_version"] == "v0.0.0-test"
    assert sorted(body["manifest"]) == sorted(gateway.CATALOG)
    assert body["manifest"]["atl24r3"] == "s3://bucket/folder/ams/atl24r3-2026-12-15-00-00-00.db"
    assert body["manifest"]["3dep"] is None

def test_info_error(call, monkeypatch):
    # a failure to read the manifest is an error, not a missing entry
    def read_manifest(key):
        raise ConnectionError("dynamodb unreachable")
    monkeypatch.setattr(gateway, "read_manifest", read_manifest)
    status, body = call("info")
    assert status == 500
    assert body["error"] == "internal_error"

def test_base64_body(call, invocations):
    status, body = call("generate_atl24", REQUESTS["generate_atl24"], base64_encoded=True)
    assert status == 202
    assert json.loads(invocations[0]["Payload"])["request"] == REQUESTS["generate_atl24"]

def test_unknown_api(call, invocations):
    # not described by the spec, so invoked without validation
    response = gateway.lambda_main({"pathParameters": {"proxy": "unknown"}, "body": "{}"}, CONTEXT)
    assert response["statusCode"] == 404
    assert json.loads(response["body"])["error"] == "not_found"
    assert invocations == []

def test_invalid_json(call, invocations):
    status, body = call("generate_atl24", raw="{not json", validate_request=False)
    assert status == 500
    assert body["error"] == "internal_error"
    assert invocations == []
