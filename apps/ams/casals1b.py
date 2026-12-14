import duckdb
import boto3
import pyarrow.compute
import dbutils
from ams import *

# ###############################
# Cached
# ###############################

_s3 = None

# ###############################
# API Functions
# ###############################

def query_api(event, db):
    state = {'WHERE': False}
    table = db.execute(f"""
        SELECT *
        FROM casals1bdb
        {dbutils.build_time_query(state, event)}
        {dbutils.build_polygon_query(state, event)}
    """).to_arrow_table()
    hits = len(table)
    granules_column = table.column("granule")
    unique_granules = pyarrow.compute.unique(granules_column)
    response = {"hits": hits, "granules":unique_granules.to_pylist()}
    return response

def search_mask_api(event, _db):
    global _s3
    if not _s3: _s3 = boto3.client('s3')
    response = _s3.get_object(Bucket=PROJECT_BUCKET, Key=f'{PROJECT_FOLDER}/ams/casals1b.geojson')
    return response['Body']

# ###############################
# Lambdas
# ###############################

def lambda_main(event, context):
    return lambda_handler(event, "casals1b", {
        "query": query_api,
        "search_mask": search_mask_api
    })
