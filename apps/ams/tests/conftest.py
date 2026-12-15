import os
import types
import duckdb
import importlib
import pytest

# #######################
# Environment
#
#   The modules create their aws clients and tables when imported, so the environment is set
#   here, before pytest imports any test module.  No aws call is made by the tests: the table
#   names only have to be set, and the region only has to resolve.
# #######################

os.environ["ENVIRONMENT_VERSION"] = "v0.0.0-test"
os.environ.setdefault("AWS_DEFAULT_REGION", "us-west-2")
os.environ.setdefault("MANIFEST_TABLE", "test-manifest")
os.environ.setdefault("JOBS_TABLE", "test-jobs")

import ams

# #######################
# Databases
#
#   The lambda functions look up the location of their database in the manifest (dynamodb),
#   so read_manifest is replaced to point them at the local copies of the databases instead.
#
#   The local copies predate the metadata table that the generate apis add to each database,
#   so when a database has none, a temporary one (which a read-only connection allows) is
#   created in its place; once the local copies are regenerated, their own is used.
# #######################

DATA_DIR = "/data"

DATABASES = {
    "atl03r7": f'{DATA_DIR}/atl03.db',
    "atl13r7": f'{DATA_DIR}/atl13r7.db',
    "atl24r3": f'{DATA_DIR}/atl24r3.db',
    "casals1b": f'{DATA_DIR}/casals1b.db',
    "is2gt": f'{DATA_DIR}/is2gt.db',
    "3dep": f'{DATA_DIR}/3dep.db',
}

CASALS1B_SEARCH_MASK = f'{DATA_DIR}/casals1b.geojson'

def read_manifest(key):
    return DATABASES[key]

def connect(database, read_only=False):
    db = duckdb.connect(database, read_only=read_only)
    if db.execute("SELECT count(*) FROM information_schema.tables WHERE table_name = 'metadata'").fetchone()[0] == 0:
        db.execute("CREATE TEMP TABLE metadata AS SELECT * FROM (VALUES ('source', ?)) AS metadata(key, value)", [database])
    return db

ams.read_manifest = read_manifest
ams.duckdb = types.SimpleNamespace(connect=connect) # only open_database connects to a database in ams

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
