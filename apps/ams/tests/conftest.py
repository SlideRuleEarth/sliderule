import os
import importlib
import pytest

# #######################
# Environment
#
#   The lambda functions open their databases when imported, so the environment and the
#   database locations are set here, before pytest imports any test module.  The functions
#   import the locations from ams with `from ams import *`, so overriding them in ams first
#   points the functions at the local copies of the databases instead of s3.
# #######################

os.environ["ENVIRONMENT_VERSION"] = "v0.0.0-test"

import ams

DATA_DIR = "/data"

ams.ATL03_DB = f'{DATA_DIR}/atl03.db'
ams.ATL13_DB = f'{DATA_DIR}/atl13r7.db'
ams.ATL24_DB = f'{DATA_DIR}/atl24r3.db'
ams.USGS3DEP_DB = f'{DATA_DIR}/3dep.db'
ams.CASALS1B_DB = f'{DATA_DIR}/casals1b.db'
ams.CASALS1B_SEARCH_MASK = f'{DATA_DIR}/casals1b.geojson'
ams.IS2GT_DB = f'{DATA_DIR}/is2gt.db'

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
