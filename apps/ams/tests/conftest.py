import importlib
import pytest

# #######################
# Environment
#
#   The lambda functions are pointed at the local copies of their databases (see localdb.py)
#   here, before pytest imports any test module.
# #######################

import localdb

localdb.install("v0.0.0-test")

import validation

# #######################
# Fixtures
# #######################

@pytest.fixture
def invoke():
    """
    Invoke a lambda function by name (the module holding its handler, e.g. "atl24") with an event,
    validating the event and the returned payload against the openapi spec
    """
    def _invoke(function, event):
        handler = importlib.import_module(function).lambda_main
        return validation.validate(function, handler)(event)
    return _invoke

@pytest.fixture
def query(invoke):
    """
    Invoke a lambda function and return the result, failing the test if it returned an error
    """
    def _query(function, event):
        response = invoke(function, event)
        assert "error" not in response, response
        return response["result"]
    return _query
