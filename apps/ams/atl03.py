import duckdb
from ams import *

# ###############################
# Cached
# ###############################

# open database
db = duckdb.connect(ATL03_DB, read_only=True)

# ###############################
# API Functions
# ###############################

def query_api(event):
    granule = "ATL03" + event["granule"][5:36] + ".h5" # best effort conversion to ATL03 granule name
    table = db.execute("""
        SELECT *
        FROM atl03db
        WHERE granule == ?
            AND shift_N_m IS NOT NULL
            AND shift_E_m IS NOT NULL
            AND shift_U_m IS NOT NULL
    """, [granule]).to_arrow_table()
    response = {}
    for row in table.to_pylist():
        response[row["beam"]] = {
            "shift_N_m": row["shift_N_m"],
            "shift_E_m": row["shift_E_m"],
            "shift_U_m": row["shift_U_m"]
        }
    return response

# ###############################
# Lambdas
# ###############################

def lambda_main(event, context):
    return lambda_handler(event, ATL03_DB, {
        "query": query_api
    })
