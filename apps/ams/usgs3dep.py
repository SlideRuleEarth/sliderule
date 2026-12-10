import duckdb
import dbutils
from ams import *
from datetime import datetime, date

# ###############################
# Cached
# ###############################

# open database
db = duckdb.connect(USGS3DEP_DB, read_only=True)
db.execute("LOAD spatial;")

# ###############################
# API Functions
# ###############################

def query_api(event):
    state = {'WHERE': False}
    table = db.execute(f"""
        SELECT *
        FROM "3depdb"
        {dbutils.build_time_query(state, event, "start_datetime")}
        {dbutils.build_polygon_query(state, event)}
    """).to_arrow_table()
    hits = len(table)
    response = {
        "type": "FeatureCollection",
        "features": [],
        "hits": hits
    }
    for i in range(hits):
        row = table.slice(i, i+1)
        assets = row.column("assets")[0].as_py()
        bbox = row.column("bbox")[0].as_py()
        minX = bbox["xmin"]
        maxX = bbox["xmax"]
        minY = bbox["ymin"]
        maxY = bbox["ymax"]
        feature = {
            "type": "Feature",
            "id": str(row.column("id")[0]),
            "geometry": {
                "type": "Polygon",
                "coordinates": [[[minX, minY], [maxX, minY], [maxX, maxY], [minX, maxY], [minX, minY]]]
            },
            "properties": {
                "datetime": row.column("start_datetime")[0].as_py().isoformat() + "Z",
                "url": assets["elevation"]["href"]
            }
        }
        response["features"].append(feature)
    return response

def info_api(event):
    table = db.execute(f"""
        SELECT *
        FROM "3depdb"
        WHERE id == '{event["id"]}'
    """).to_arrow_table().slice(0, 1)
    row = {}
    for col in table.column_names:
        val = table.column(col)[0]  # get first row value (Arrow scalar)
        py_val = val.as_py() # convert PyArrow scalar to Python object
        if isinstance(py_val, list):
            row[col] = py_val
        elif isinstance(py_val, (datetime, date)):
            row[col] = py_val.isoformat() + "Z"
        elif not isinstance(py_val, (bytes, bytearray)):
            row[col] = py_val
    return row

# ###############################
# Lambda
# ###############################

def lambda_main(event, context):
    return lambda_handler(event, USGS3DEP_DB, {
        "query": query_api,
        "info": info_api
    })
