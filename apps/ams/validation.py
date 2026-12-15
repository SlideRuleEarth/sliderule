#
# OpenAPI validation of the AMS lambda functions; used only by the pytests
#
#   Each lambda invocation is described in openapi/openapi.yml as a POST to /{function}/{action}
#   whose body is the invocation event and whose response is the payload returned by the function.
#
#   The gateway is an http api, so each of its apis is described as the POST to /{api} that api
#   gateway turns into an event for the gateway lambda, and the http response the lambda returns.
#

import json
import base64
from pathlib import Path
from functools import wraps

from openapi_core import OpenAPI
from openapi_core.testing import MockRequest, MockResponse

# the spec's server is relative (/), so only the path is matched and any host will do
HOST_URL = "http://localhost"

# the gateway paths have their own server in the spec, which the host has to match
GATEWAY_URL = "https://ams.slideruleearth.io"

# create OpenAPI object (from_file_path resolves $ref to external files)
openapi = OpenAPI.from_file_path(Path(__file__).parent / "openapi" / "openapi.yml")

def validate(function, handler):
    """
    Wrap the lambda handler of `function` so that each invocation validates the event against
    the spec before calling it, and validates the payload it returns; raises on any mismatch
    """
    @wraps(handler)
    def wrapper(event, context=None):
        # --- Validate request ---
        openapi_request = MockRequest(HOST_URL, "post", f'/{function}/{event.get("action")}', data=json.dumps(event).encode())
        try:
            openapi.validate_request(openapi_request)
        except Exception:
            print(f"[OPENAPI] Request validation failed: {function} {json.dumps(event)[:500]}")
            raise

        # --- Call lambda ---
        response = handler(event, context)

        # --- Validate response ---
        payload = json.dumps(response) # lambda returns the payload serialized as json
        try:
            openapi.validate_response(openapi_request, MockResponse(payload.encode()))
        except Exception:
            print(f"[OPENAPI] Response validation failed: {function} {payload[:500]}")
            raise

        return json.loads(payload)

    return wrapper

def validate_gateway(handler, validate_request=True):
    """
    Wrap the gateway lambda handler so that each api gateway event is validated against the spec
    before calling it (unless validate_request is false, for requests the spec does not allow),
    and the response it returns is validated as well; raises on any mismatch
    """
    @wraps(handler)
    def wrapper(event, context=None):
        api = event["pathParameters"]["proxy"]
        body = event.get("body")
        if body is not None and event.get("isBase64Encoded"):
            body = base64.b64decode(body).decode()
        openapi_request = MockRequest(GATEWAY_URL, "post", f'/{api}', data=body.encode() if body is not None else None)

        # --- Validate request ---
        if validate_request:
            try:
                openapi.validate_request(openapi_request)
            except Exception:
                print(f"[OPENAPI] Request validation failed: /{api} {str(body)[:500]}")
                raise

        # --- Call lambda ---
        response = handler(event, context)

        # --- Validate response ---
        try:
            openapi.validate_response(openapi_request, MockResponse(response["body"].encode(), status_code=response["statusCode"], content_type=response["headers"]["Content-Type"]))
        except Exception:
            print(f"[OPENAPI] Response validation failed: /{api} {response['statusCode']} {response['body'][:500]}")
            raise

        return response

    return wrapper
