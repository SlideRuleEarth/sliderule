import duckdb
import dbutils
from ams import *

# ###############################
# Cached
# ###############################

# open database
db = duckdb.connect(IS2GT_DB, read_only=True)
db.execute("LOAD spatial;")

# ###############################
# API Functions
# ###############################

def query_api(event):
    state = {'WHERE': False}
    table = db.execute(f"""
        SELECT
            time,
            ST_X(geometry) AS lon,
            ST_Y(geometry) AS lat
        FROM is2gtdb
        {dbutils.build_radius_query(state, event)}
        {dbutils.build_time_query(state, event)}
        {dbutils.build_polygon_query(state, event)}
    """).to_arrow_table()
    hits = len(table)
    lon = table.column("lon").to_pylist()
    lat = table.column("lat").to_pylist()
    times = [t.as_py().isoformat() + "Z" for t in table.column("time")]
    return {"hits": hits, "time": times, "lon": lon, "lat": lat}

def legacy_api(event):
    data = {
        "lon": event.get("lon", type=float),
        "lat": event.get("lat", type=float),
        "r": event.get("r", type=float),
        "u": event.get("u"),
    }
    state = {'WHERE': False}
    table = db.execute(f"""
        SELECT
            time,
            ST_X(geometry) AS lon,
            ST_Y(geometry) AS lat
        FROM is2gtdb
        {dbutils.build_radius_query(state, data)}
    """).to_arrow_table()
    dts = [t.as_py() for t in table.column("time")]
    d = [dt.strftime("%d-%m-%Y") for dt in dts] # dates DD-MM-YYYY
    t = [dt.strftime("%H:%M:%S") for dt in dts] # times HH:MM:SS
    lon = table.column("lon").to_pylist()
    lat = table.column("lat").to_pylist()
    result = [{"date": r[0], "time": r[1], "lon": r[2], "lat": r[3]} for r in zip(d, t, lon, lat)]
    return {"state": True, "result": result}

# ###############################
# Lambda
# ###############################

def lambda_main(event, context):
    return lambda_handler(event, db, {
        "query": query_api,
        "legacy": legacy_api
    })
