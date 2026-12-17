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
#   The gateway's aws clients are replaced: the jobs table and the log streams are held in
#   memory, and invoking the lambda only records the invocation, which a test runs by passing its payload back to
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

class MockLogs:
    """In-memory cloudwatch logs; get_log_events reads page_size events at a time, and returns the token it was given at the end of the stream, as cloudwatch does"""
    def __init__(self, page_size=3):
        self.streams = {}
        self.page_size = page_size
        self.reads = 0
    def get_log_events(self, logGroupName, logStreamName, startFromHead, nextToken=None):
        assert logGroupName == gateway.LOG_GROUP
        assert startFromHead
        self.reads += 1
        messages = self.streams.get(logStreamName, [])
        start = int(nextToken[2:]) if nextToken else 0
        page = messages[start:start + self.page_size]
        return {"events": [{"message": message} for message in page], "nextForwardToken": f"f/{start + len(page)}"}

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
    "generate_is2gt": {"source": "s3://bucket/folder/ams/is2gt/IS2_RGTs_cycle31_date_time.zip,s3://bucket/folder/ams/is2gt/IS2_RGTs_cycle32_date_time.zip", "db": "s3://bucket/folder/ams/is2gt-2026-12-15-00-00-00.db", "skipped": [{"cycle": 1, "file": "IS2_RGT_0107.kml", "error": "not on the ground track"}, {"cycle": 30, "error": "unable to download cycle 30"}]},
}

# requests accepted by each gateway api
REQUESTS = {
    "build_manifest": None,
    "generate_3dep": None,
    "generate_atl03": {"csv_file": "atl03.csv"},
    "generate_atl13": {"shapefile": "mask.shp", "mappings": "mappings.json", "granules": "granules.csv"},
    "generate_atl24": {"csv_file": "atl24.csv.gz"},
    "generate_casals1b": {"csv_file": "casals1b.csv"},
    "generate_is2gt": {"cycles": [31, 32]},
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
def logs(monkeypatch):
    client = MockLogs()
    monkeypatch.setattr(gateway, "_logs", client)
    return client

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

def invocation_logs(request_id, lines, end=True):
    """Return the log messages of an invocation, as lambda writes them"""
    messages = [f"START RequestId: {request_id} Version: $LATEST\n"] + [f"{line}\n" for line in lines]
    if end:
        messages += [f"END RequestId: {request_id}\n", f"REPORT RequestId: {request_id}\tDuration: 1.00 ms\n"]
    return messages

def run_logged_job(call, invocations, logs, lines, end=True):
    """Start and run a job whose invocation shares its log stream with the ones before and after it; returns the job id and the job's messages"""
    job_id = call("generate_atl24", REQUESTS["generate_atl24"])[1]["job_id"]
    run(invocations[0])
    messages = invocation_logs(CONTEXT.aws_request_id, lines, end)
    logs.streams[CONTEXT.log_stream_name] = (
        invocation_logs("11111111-1111-1111-1111-111111111111", ["before"]) +
        messages +
        (invocation_logs("22222222-2222-2222-2222-222222222222", ["after"]) if end else [])
    )
    return job_id, messages

def test_logs(call, invocations, apis, logs):
    job_id, messages = run_logged_job(call, invocations, logs, [f"line {i}" for i in range(10)])
    status, body = call("logs", {"job_id": job_id})
    assert status == 200
    assert body == {"job_id": job_id, "logs": "".join(messages[:-1]), "truncated": False} # through the END line
    assert logs.reads > 1

def test_logs_running(call, invocations, apis, logs):
    job_id, messages = run_logged_job(call, invocations, logs, ["line 0", "line 1"], end=False)
    status, body = call("logs", {"job_id": job_id})
    assert status == 200
    assert body["logs"] == "".join(messages)
    assert not body["truncated"]

def test_logs_pending(call, logs):
    job_id = call("generate_atl24", REQUESTS["generate_atl24"])[1]["job_id"]
    status, body = call("logs", {"job_id": job_id})
    assert status == 200
    assert body == {"job_id": job_id, "logs": "", "truncated": False}
    assert logs.reads == 0

@pytest.mark.parametrize("tail", [False, True])
def test_logs_truncated(call, invocations, apis, logs, monkeypatch, tail):
    job_id, messages = run_logged_job(call, invocations, logs, [f'line "{i}"' for i in range(10)])
    messages = messages[:-1] # through the END line
    kept = messages[-4:] if tail else messages[:4]
    monkeypatch.setattr(gateway, "MAX_LOGS_SIZE", sum(gateway.log_size(message) for message in kept))
    status, body = call("logs", {"job_id": job_id, "tail": tail})
    assert status == 200
    assert body["logs"] == "".join(kept)
    assert body["truncated"]

@pytest.mark.parametrize("tail", [False, True])
def test_logs_fit_response(call, invocations, apis, logs, tail):
    # more logs than fit in a lambda response, with characters that json escapes
    job_id, messages = run_logged_job(call, invocations, logs, [f'{i:06d} "quoted" \\path\ttab' + "x" * 200 for i in range(40000)])
    logs.page_size = 10000
    response = gateway.lambda_main({"pathParameters": {"proxy": "logs"}, "body": json.dumps({"job_id": job_id, "tail": tail})}, CONTEXT)
    size = len(json.dumps(response))
    assert 6 * 1024 * 1024 - 128 * 1024 < size <= 6 * 1024 * 1024
    body = json.loads(response["body"])
    assert body["truncated"]
    if tail:
        assert body["logs"].endswith(messages[-2]) # through the END line
        assert not body["logs"].startswith(messages[0])
    else:
        assert body["logs"].startswith(messages[0])
        assert messages[-2] not in body["logs"]

def test_logs_unknown_job(call, logs):
    status, body = call("logs", {"job_id": "00000000-0000-0000-0000-000000000000"})
    assert status == 404
    assert body["error"] == "not_found"
    assert logs.reads == 0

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
