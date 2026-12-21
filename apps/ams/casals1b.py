import os
import duckdb
import boto3
import pyarrow.compute
import dbutils
from datetime import datetime, timezone
from ams import *

# ###############################
# Cached
# ###############################

_s3 = None

# ###############################
# Gateway API Functions
# ###############################

def generate_gateway_api(event):
    """
    For the code used to generate the csv input file, see:
        - targets/casals/scripts/casals_collection.py
    """
    generated = datetime.now(timezone.utc)
    s3_key = f'{PROJECT_FOLDER}/ams/casals1b-{generated.strftime("%Y-%m-%d-%H-%M-%S")}.db'
    # reading input (only a filename is taken from the request, so the csv can only come from the ams folder)
    csv_file = f's3://{PROJECT_BUCKET}/{PROJECT_FOLDER}/ams/casals1b/{os.path.basename(event["csv_file"])}'
    db_file = "/tmp/casals1b.db"
    # creating database
    print(f'Creating duckdb database {db_file} from {csv_file}')
    if os.path.exists(db_file):
        os.remove(db_file)
    db = duckdb.connect(db_file)
    db.execute("""
        LOAD spatial;
        SET TimeZone = 'UTC';
    """)
    # csv is written by utils/casals_gen_db.py with columns granule, begin_time, geometry (as WKT)
    db.execute("""
        CREATE TABLE casals1bdb AS
        SELECT
            granule,
            ST_GeomFromText(geometry) AS geometry,
            CAST(begin_time AS TIMESTAMP) AS begin_time
        FROM read_csv(?, header = true, types = {'granule': 'VARCHAR', 'begin_time': 'VARCHAR', 'geometry': 'VARCHAR'})
        ORDER BY begin_time;
    """, [csv_file])
    db.execute("""
        CREATE INDEX idx_begin_time ON casals1bdb(begin_time);
        CREATE INDEX idx_granule ON casals1bdb(granule);
        CREATE INDEX idx_geom ON casals1bdb USING RTREE(geometry);
    """)
    # adding metadata
    print(f'Adding metadata')
    db.execute("""
        CREATE TABLE metadata (key VARCHAR PRIMARY KEY, value VARCHAR);
        INSERT INTO metadata VALUES (?, ?), (?, ?), (?, ?)
        """, [
        "source", csv_file,
        "generated", generated.isoformat(),
        "environment_version", ENVIRONMENT_VERSION,
    ])
    db.close()
    # upload database (named so that build_manifest picks it up as the latest database)
    print(f'Uploading {db_file} to s3://{PROJECT_BUCKET}/{s3_key}')
    boto3.client('s3').upload_file(db_file, PROJECT_BUCKET, s3_key)
    # clean up local files (/tmp persists across invocations of a warm lambda)
    os.remove(db_file)
    return {"source": csv_file, "db": f's3://{PROJECT_BUCKET}/{s3_key}'}

# ###############################
# API Functions
# ###############################

def query_api(event, db):
    state = dbutils.query_state()
    table = db.sql(f"""
        SELECT granule
        FROM casals1bdb
        {dbutils.build_time_query(state, event)}
        {dbutils.build_polygon_query(state, event)}
    """, params=state['params']).to_arrow_table()
    hits = len(table)
    granules_column = table.column("granule")
    unique_granules = pyarrow.compute.unique(granules_column)
    response = {"hits": hits, "granules":unique_granules.to_pylist()}
    return response

def search_mask_api(event, _db):
    global _s3
    if not _s3: _s3 = boto3.client('s3')
    response = _s3.get_object(Bucket=PROJECT_BUCKET, Key=f'{PROJECT_FOLDER}/ams/casals1b.geojson')
    return response['Body'].read().decode() # the body is a stream, which the lambda runtime cannot serialize

# ###############################
# Lambdas
# ###############################

def lambda_main(event, context):
    return lambda_handler(event, "casals1b", {
        "query": query_api,
        "search_mask": search_mask_api,
        "info": lambda event, db: {}
    })
