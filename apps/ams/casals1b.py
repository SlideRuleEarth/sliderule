import duckdb
import pyarrow
import dbutils
from ams import *

# ###############################
# Cached
# ###############################

# open database
db = duckdb.connect(CASALS1B_DB, read_only=True)

# ###############################
# API Functions
# ###############################

def query_api(event):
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

def search_mask_api():
    with open(CASALS1B_SEARCH_MASK, "r") as file:
        contents = file.read()
    return contents

# ###############################
# Lambdas
# ###############################

def lambda_main(event, context):
    return lambda_handler(event, db, {
        "query": query_api,
        "search_mask_api": search_mask_api
    })
