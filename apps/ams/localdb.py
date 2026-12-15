#
# Local copies of the AMS databases, for running the lambda functions outside of AWS; used by the
# pytests and by the local server (local.py)
#
#   The lambda functions look up the location of their database in the manifest (dynamodb), and
#   casals1b reads its search mask from s3. install() replaces both so that the functions use the
#   local copies in AMS_DATA_DIR (default /data) instead, and makes no aws call.
#
#   The local copies predate the metadata table that the generate apis add to each database, so
#   when a database has none, a temporary one (which a read-only connection allows) is created in
#   its place; once the local copies are regenerated, their own is used.
#

import os
import io
import types
import duckdb

# ###############################
# Databases
# ###############################

DATA_DIR = os.environ.get("AMS_DATA_DIR", "/data")

DATABASES = {
    "atl03r7": f'{DATA_DIR}/atl03.db',
    "atl13r7": f'{DATA_DIR}/atl13r7.db',
    "atl24r3": f'{DATA_DIR}/atl24r3.db',
    "casals1b": f'{DATA_DIR}/casals1b.db',
    "is2gt": f'{DATA_DIR}/is2gt.db',
    "3dep": f'{DATA_DIR}/3dep.db',
}

CASALS1B_SEARCH_MASK = f'{DATA_DIR}/casals1b.geojson'

# ###############################
# Replacements
# ###############################

def read_manifest(key):
    return DATABASES[key]

def connect(database, read_only=False):
    db = duckdb.connect(database, read_only=read_only)
    if db.execute("SELECT count(*) FROM information_schema.tables WHERE table_name = 'metadata'").fetchone()[0] == 0:
        db.execute("CREATE TEMP TABLE metadata AS SELECT * FROM (VALUES ('source', ?)) AS metadata(key, value)", [database])
    return db

class LocalS3:
    """Serves the objects of the ams folder from the data directory, in place of s3"""
    def get_object(self, Bucket, Key):
        with open(f'{DATA_DIR}/{os.path.basename(Key)}', "rb") as f:
            return {"Body": io.BytesIO(f.read())}

# ###############################
# Install
# ###############################

def install(environment_version):
    """
    Set up the environment and point the lambda functions at the local databases; must be called
    before any lambda module is imported, because they create their aws clients and tables when
    imported (no aws call is made: the table names only have to be set, and the region only has
    to resolve)
    """
    os.environ["ENVIRONMENT_VERSION"] = environment_version
    os.environ.setdefault("AWS_DEFAULT_REGION", "us-west-2")
    os.environ.setdefault("MANIFEST_TABLE", "local-manifest")
    os.environ.setdefault("JOBS_TABLE", "local-jobs")

    import ams
    ams.read_manifest = read_manifest
    ams.duckdb = types.SimpleNamespace(connect=connect) # only open_database connects to a database in ams

    import casals1b
    casals1b._s3 = LocalS3()

    return ams

def missing():
    """Return the local files that do not exist"""
    return [path for path in [*DATABASES.values(), CASALS1B_SEARCH_MASK] if not os.path.exists(path)]
