#
# Local AMS server
#
#   Runs the AMS query functions in this process, against the local copies of their databases
#   (see localdb.py), behind the AWS Lambda Invoke API, so that a SlideRule server running locally
#   can use them in place of the deployed functions:
#
#       $ make ams-local                                         # this server, on port 9000
#       $ make run AMS_LAMBDA_ENDPOINT=http://localhost:9000     # node invokes the local functions
#
#   A function is invoked by name, as `ams-{namespace}-{function}`; the namespace is ignored, so
#   any namespace the node is configured with works. Each connection is served by its own thread
#   (clients keep idle connections open between requests), but the functions are invoked one at
#   a time, because they share a cached database connection.
#

import re
import sys
import json
import time
import uuid
import argparse
import importlib
import threading
import traceback
from urllib.parse import urlsplit, unquote
from http.server import ThreadingHTTPServer, BaseHTTPRequestHandler

# ###############################
# Globals
# ###############################

FUNCTIONS = ["atl03", "atl13", "atl24", "casals1b", "is2gt", "usgs3dep"]

INVOKE_PATH = re.compile(r'^/2015-03-31/functions/([^/]+)/invocations$')

INVOKE_LOCK = threading.Lock() # serializes invocations

# ###############################
# Request Handler
# ###############################

class LambdaInvokeHandler(BaseHTTPRequestHandler):
    """Handles the requests of the Lambda Invoke API that a synchronous invocation makes"""

    protocol_version = "HTTP/1.1" # keeps the connection open between requests, as the aws sdk expects

    def do_POST(self):
        start = time.time()
        request_id = str(uuid.uuid4())
        body = self.rfile.read(int(self.headers.get("Content-Length", 0)))
        # find function
        match = INVOKE_PATH.match(urlsplit(self.path).path)
        if match is None:
            return self.error(404, "UnknownOperationException", f'unknown operation: POST {self.path}')
        name = unquote(match.group(1))
        function = name.split(":")[-1].rsplit("-", 1)[-1] # name may be an arn, and ends with the function
        if function not in FUNCTIONS:
            return self.error(404, "ResourceNotFoundException", f'Function not found: {name}')
        invocation_type = self.headers.get("X-Amz-Invocation-Type", "RequestResponse")
        if invocation_type != "RequestResponse":
            return self.error(400, "InvalidParameterValueException", f'unsupported invocation type: {invocation_type}')
        # parse event
        try:
            event = json.loads(body or b'{}')
        except ValueError:
            return self.error(400, "InvalidRequestContentException", "Could not parse request body into json")
        # invoke function; an exception escaping the handler is a function error, as in lambda
        headers = {"X-Amz-Executed-Version": "$LATEST", "x-amzn-RequestId": request_id}
        try:
            with INVOKE_LOCK:
                payload = json.dumps(importlib.import_module(function).lambda_main(event, None))
        except TypeError as e:
            payload = json.dumps({"errorMessage": f'Unable to marshal response: {e}', "errorType": "Runtime.MarshalError", "requestId": request_id})
            headers["X-Amz-Function-Error"] = "Unhandled"
        except Exception as e:
            traceback.print_exc()
            payload = json.dumps({"errorMessage": f'{e}', "errorType": type(e).__name__, "requestId": request_id})
            headers["X-Amz-Function-Error"] = "Unhandled"
        self.respond(200, payload, headers)
        print(f'{name} {event.get("action") if isinstance(event, dict) else None} -> {headers.get("X-Amz-Function-Error", "ok")} ({len(payload)} bytes, {time.time() - start:.3f}s)', flush=True)

    def error(self, status, error_type, message):
        """Respond with an error of the Lambda API itself (not of the function)"""
        self.respond(status, json.dumps({"Type": "User", "message": message}), {"x-amzn-ErrorType": error_type})
        print(f'{self.path} -> {status} {error_type}: {message}', flush=True)

    def respond(self, status, payload, headers):
        data = payload.encode()
        self.send_response(status)
        self.send_header("Content-Type", "application/json")
        self.send_header("Content-Length", str(len(data)))
        for key, value in headers.items():
            self.send_header(key, value)
        self.end_headers()
        self.wfile.write(data)

    def log_message(self, format, *args):
        pass # each invocation is logged by do_POST instead

def make_server(host, port):
    """Create the server; the lambda functions must already be pointed at the local databases"""
    for function in FUNCTIONS:
        importlib.import_module(function) # fail now, not on the first request
    return ThreadingHTTPServer((host, port), LambdaInvokeHandler)

# ###############################
# Main
# ###############################

if __name__ == '__main__':
    parser = argparse.ArgumentParser(description="Run the AMS query functions locally behind the Lambda Invoke API")
    parser.add_argument("--host", default="127.0.0.1", help="address to listen on")
    parser.add_argument("--port", type=int, default=9000, help="port to listen on")
    args = parser.parse_args()

    import localdb
    localdb.install("local")
    for path in localdb.missing():
        print(f'Warning: {path} does not exist; requests that need it will fail', file=sys.stderr)

    server = make_server(args.host, args.port)
    print(f'Serving the AMS functions ({", ".join(FUNCTIONS)}) from {localdb.DATA_DIR} at http://{args.host}:{server.server_port}', flush=True)
    try:
        server.serve_forever()
    except KeyboardInterrupt:
        pass
