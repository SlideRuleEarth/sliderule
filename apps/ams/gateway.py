import json
import traceback
from ams import *
import usgs3dep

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

# ###############################
# Lambdas
# ###############################

def lambda_main(event, context):
    try:
        gateway_apis = {
            "build_manifest": build_manifest_gateway_api,
            "generate_3dep": usgs3dep.generate_gateway_api
        }
        result = gateway_apis[event["action"]](event)
        return json_response(200, result)
    except Exception:
        traceback.print_exc()
        return json_response(500, {
            'error': 'internal_error',
            'error_description': 'unhandled exception'
        })
