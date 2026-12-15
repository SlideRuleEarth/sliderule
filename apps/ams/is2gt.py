import os
import boto3
import duckdb
import dbutils
from datetime import datetime, timezone
from ams import *

# ###############################
# Gateway API Functions
# ###############################

def generate_gateway_api(event):
    generated = datetime.now(timezone.utc)
    s3_key = f'{PROJECT_FOLDER}/ams/is2gt-{generated.strftime("%Y-%m-%d-%H-%M-%S")}.db'
    # reading input (only a filename is taken from the request, so the csv can only come from the ams folder)
    csv_file = f's3://{PROJECT_BUCKET}/{PROJECT_FOLDER}/ams/{os.path.basename(event["csv_file"])}'
    db_file = "/tmp/is2gt.db"
    # creating database
    print(f'Creating duckdb database {db_file} from {csv_file}')
    if os.path.exists(db_file):
        os.remove(db_file)
    db = duckdb.connect(db_file)
    db.execute("""
        LOAD spatial;
        SET TimeZone = 'UTC';
    """)
    # csv has no header and rows of "lon,lat,DD-MM-YYYY HH:MM:SS,lon,lat" (the first row carries two extra fields, hence null_padding)
    db.execute("""
        CREATE TABLE is2gtdb AS
        SELECT
            ST_Point(CAST(lon AS DOUBLE), CAST(lat AS DOUBLE)) AS geometry,
            strptime(time, '%d-%m-%Y %H:%M:%S') AS time
        FROM read_csv(?, header = false, all_varchar = true, null_padding = true, names = ['lon0', 'lat0', 'time', 'lon', 'lat'])
        ORDER BY time;
    """, [csv_file])
    db.execute("""
        CREATE INDEX idx_time ON is2gtdb(time);
        CREATE INDEX idx_geom ON is2gtdb USING RTREE(geometry);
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
        SELECT
            time,
            ST_X(geometry) AS lon,
            ST_Y(geometry) AS lat
        FROM is2gtdb
        {dbutils.build_radius_query(state, event)}
        {dbutils.build_time_query(state, event, "time")}
        {dbutils.build_polygon_query(state, event)}
    """, params=state['params']).to_arrow_table()
    hits = len(table)
    lon = table.column("lon").to_pylist()
    lat = table.column("lat").to_pylist()
    times = [t.as_py().isoformat() + "Z" for t in table.column("time")]
    return {"hits": hits, "time": times, "lon": lon, "lat": lat}

def legacy_api(event, db):
    data = {k: event[k] for k in ("lon", "lat", "r", "u") if k in event} # radius search only
    state = dbutils.query_state()
    table = db.sql(f"""
        SELECT
            time,
            ST_X(geometry) AS lon,
            ST_Y(geometry) AS lat
        FROM is2gtdb
        {dbutils.build_radius_query(state, data)}
    """, params=state['params']).to_arrow_table()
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
    return lambda_handler(event, "is2gt", {
        "query": query_api,
        "legacy": legacy_api
    })
