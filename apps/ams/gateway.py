import os
import json
import uuid
import time
import base64
import boto3
from boto3.dynamodb.conditions import Attr
import traceback
from datetime import datetime, timezone
from ams import *
import usgs3dep
import atl03
import atl13
import atl24
import casals1b
import is2gt

# ###############################
# Environment
# ###############################

JOBS_TABLE = os.environ.get("JOBS_TABLE")

# ###############################
# Globals
# ###############################

JOB_TTL = 7 * 24 * 60 * 60 # seconds that a job record is kept
ACTIVE_JOB_STATUSES = ["pending", "running"] # statuses of jobs that have not yet finished

# all gateway apis run asynchronously; the caller gets back a job id to poll with the status api
# (status, jobs, and info are handled separately in lambda_main, and return immediately)
GATEWAY_APIS = {
    "build_manifest": build_manifest_gateway_api,
    "generate_3dep": usgs3dep.generate_gateway_api,
    "generate_atl03": atl03.generate_gateway_api,
    "generate_atl13": atl13.generate_gateway_api,
    "generate_atl24": atl24.generate_gateway_api,
    "generate_casals1b": casals1b.generate_gateway_api,
    "generate_is2gt": is2gt.generate_gateway_api
}

# ###############################
# Cached
# ###############################

_lambda = boto3.client('lambda')
_jobs = boto3.resource('dynamodb').Table(JOBS_TABLE)

# ###############################
# Helper Functions
# ###############################

def json_response(status_code, body, headers=None):
    """Return a JSON API response with headers."""
    response = {
        'statusCode': status_code,
        'headers': {
            'Content-Type': 'application/json'
        }
    }
    # add base headers
    if headers is not None:
        response['headers'] |= headers
    # add body
    if body is not None:
        response |= {
            'body': json.dumps(body)
        }
    # return full response
    return response

def set_job(job_id, action, status, **fields):
    """Create or overwrite the record of a job."""
    _jobs.put_item(Item={
        "id": job_id,
        "action": action,
        "status": status,
        "updated": datetime.now(timezone.utc).isoformat(),
        "ttl": int(time.time()) + JOB_TTL
    } | fields)

def job_from_item(item):
    """Convert a dynamodb item into a job record that can be serialized to json."""
    job = {key: value for key, value in item.items() if key != "ttl"} # ttl is a dynamodb Decimal, which json cannot serialize
    if "result" in job:
        job["result"] = json.loads(job["result"])
    return job

def get_job(job_id):
    """Return the record of a job, or None if there is no such job."""
    item = _jobs.get_item(Key={"id": job_id}).get("Item")
    if item is None:
        return None
    return job_from_item(item)

def get_active_jobs():
    """Return the records of all jobs that are pending or running, oldest first."""
    scan_args = {"FilterExpression": Attr("status").is_in(ACTIVE_JOB_STATUSES)}
    jobs = []
    while True:
        response = _jobs.scan(**scan_args)
        jobs += [job_from_item(item) for item in response.get("Items", [])]
        if "LastEvaluatedKey" not in response:
            break
        scan_args["ExclusiveStartKey"] = response["LastEvaluatedKey"]
    return sorted(jobs, key=lambda job: job["updated"]) # iso timestamps sort chronologically

# ###############################
# Request Handlers
# ###############################

def start_job(action, request, context):
    """Record a new job and invoke this lambda asynchronously to run it."""
    job_id = str(uuid.uuid4())
    set_job(job_id, action, "pending")
    _lambda.invoke(
        FunctionName=context.function_name,
        InvocationType='Event',
        Payload=json.dumps({"async_action": action, "job_id": job_id, "request": request})
    )
    return json_response(202, {"job_id": job_id, "status": "pending"})

def run_job(event, context):
    """Run a job in the asynchronous invocation; the return value is discarded, so the outcome goes in the job record."""
    job_id = event["job_id"]
    action = event["async_action"]
    # identifies the invocation running the job, so its logs can be found
    invocation = {
        "lambda": context.function_name,
        "request_id": context.aws_request_id,
        "log_stream": context.log_stream_name
    }
    set_job(job_id, action, "running", **invocation)
    try:
        result = GATEWAY_APIS[action](event["request"])
        set_job(job_id, action, "complete", result=json.dumps(result), **invocation)
    except Exception as e:
        traceback.print_exc()
        set_job(job_id, action, "error", error=f'{e}', **invocation)

def job_status(request):
    """Return the record of the job named in the request."""
    job = get_job(request["job_id"])
    if job is None:
        return json_response(404, {
            'error': 'not_found',
            'error_description': f'unknown job: {request["job_id"]}'
        })
    return json_response(200, job)

def list_jobs():
    """Return the records of all jobs that have not yet finished."""
    return json_response(200, {"jobs": get_active_jobs()})

def get_info():
    """Return the environment version and the database each catalog product is using."""
    manifest = {}
    for product in CATALOG:
        try:
            manifest[product] = read_manifest(product)
        except RuntimeError:
            manifest[product] = None
    return json_response(200, {
        "environment_version": ENVIRONMENT_VERSION,
        "manifest": manifest
    })

# ###############################
# Lambdas
# ###############################

def lambda_main(event, context):
    # asynchronous invocation made by start_job (api gateway events never carry this key)
    if "async_action" in event:
        return run_job(event, context)
    # request from api gateway
    try:
        action = event["pathParameters"]["proxy"]
        body = event.get("body") or "{}"
        if event.get("isBase64Encoded"):
            body = base64.b64decode(body)
        request = json.loads(body)
        if action in GATEWAY_APIS:
            return start_job(action, request, context)
        elif action == "status":
            return job_status(request)
        elif action == "jobs":
            return list_jobs()
        elif action == "info":
            return get_info()
        else:
            return json_response(404, {
                'error': 'not_found',
                'error_description': f'unknown api: {action}'
            })
    except Exception:
        traceback.print_exc()
        return json_response(500, {
            'error': 'internal_error',
            'error_description': 'unhandled exception'
        })
