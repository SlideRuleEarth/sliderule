import duckdb
import pyarrow.compute
import dbutils
from ams import *

# ###############################
# Cached
# ###############################

# open database
db = duckdb.connect(ATL24_DB, read_only=True)
db.execute("LOAD spatial;")

# ###############################
# API Functions
# ###############################

def query_api(event):
    name_filter = dbutils.get_icesat2_name_filter(event)
    state = {'WHERE': False}
    table = db.execute(f"""
        SELECT *
        FROM atl24db
        {dbutils.build_time_query(state, event)}
        {dbutils.build_matching_query(state, event, "season", "season")}
        {dbutils.build_range_query(state, event, "class_bathymetry", "photons0", "photons1")}
        {dbutils.build_range_query(state, event, "bathy_depth_mean", "meandepth0", "meandepth1")}
        {dbutils.build_range_query(state, event, "bathy_depth_min", "mindepth0", "mindepth1")}
        {dbutils.build_range_query(state, event, "bathy_depth_max", "maxdepth0", "maxdepth1")}
        {dbutils.build_name_filter(state, name_filter)}
        {dbutils.build_polygon_query(state, event)}
    """).to_arrow_table()
    hits = len(table)
    granules_column = table.column("name")
    unique_granules = pyarrow.compute.unique(granules_column)
    return {"hits": hits, "granules":unique_granules.to_pylist()}

def info_api(event):
    table = db.execute("""
        SELECT beam, season, class_bathymetry, bathy_depth_mean, bathy_depth_min, bathy_depth_max, begin_time
        FROM atl24db
        WHERE name = ?
    """, [event["name"]]).to_arrow_table()
    response = {}
    for row in table.to_pylist():
        response[row["beam"]] = {
            "season": row["season"],
            "bathy_photons": row["class_bathymetry"],
            "bathy_mean_depth": row["bathy_depth_mean"],
            "bathy_min_depth": row["bathy_depth_min"],
            "bathy_max_depth": row["bathy_depth_max"],
            "begin_time": row["begin_time"].isoformat() + "Z"
        }
    return response

# ###############################
# Lambda
# ###############################

def lambda_main(event, context):
    return lambda_handler(event, ATL24_DB, {
        "query": query_api,
        "info": info_api
    })
