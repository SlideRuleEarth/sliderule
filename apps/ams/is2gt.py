import os
import boto3
import duckdb
import dbutils
import numpy as np
import pyarrow as pa
import xml.etree.ElementTree as ET
from datetime import datetime, timezone
from ams import *

# ###############################
# KML Parsing
# ###############################

KML_NS = {"kml": "http://www.opengis.net/kml/2.2"}

def coordinates(text):
    # kml coordinates are whitespace separated "lon,lat,alt" tuples
    return [tuple(float(v) for v in c.split(",")[:2]) for c in text.split()]

def read_ground_track(kml):
    """
    The kml has one LineString holding the ground track sampled once a second (with no times),
    and a timestamped Point placemark once a minute that sits on a vertex of that LineString;
    the timestamped points anchor the vertices to time, each vertex being one second after the last
    """
    root = ET.fromstring(kml)
    linestrings = root.findall(".//kml:LineString/kml:coordinates", KML_NS)
    if len(linestrings) != 1:
        raise RuntimeError(f'expected one LineString in kml, found {len(linestrings)}')
    track = coordinates(linestrings[0].text)
    vertex = {xy: i for i, xy in enumerate(track)}
    # timestamped points have descriptions of "RGT <n>\nDD-Mon-YYYY HH:MM:SS\nDOY <n>\nCycle <n>"
    anchors = []
    for placemark in root.iterfind(".//kml:Placemark", KML_NS):
        point = placemark.find("kml:Point/kml:coordinates", KML_NS)
        if point is None:
            continue
        xy = coordinates(point.text)[0]
        if xy not in vertex:
            raise RuntimeError(f'timestamped point {xy} is not on the ground track')
        description = placemark.find("kml:description", KML_NS).text.splitlines()
        time = np.datetime64(datetime.strptime(description[1].strip(), "%d-%b-%Y %H:%M:%S"), "s")
        anchors.append((vertex[xy], time))
    if len(anchors) == 0:
        raise RuntimeError('no timestamped points in kml')
    # time of the first vertex, which every anchor must agree on for the track to be once a second
    start = anchors[0][1] - np.timedelta64(anchors[0][0], "s")
    for i, time in anchors:
        if start + np.timedelta64(i, "s") != time:
            raise RuntimeError(f'vertex {i} of the ground track is at {time}, not once a second from {start}')
    lon, lat = zip(*track)
    return pa.table({
        "time": start + np.arange(len(track)).astype("timedelta64[s]"),
        "lon": np.array(lon),
        "lat": np.array(lat),
    })

# ###############################
# Gateway API Functions
# ###############################

def generate_gateway_api(event):
    generated = datetime.now(timezone.utc)
    s3_key = f'{PROJECT_FOLDER}/ams/is2gt-{generated.strftime("%Y-%m-%d-%H-%M-%S")}.db'
    # reading input (only a filename is taken from the request, so the kml can only come from the ams folder)
    kml_key = f'{PROJECT_FOLDER}/ams/{os.path.basename(event["kml_file"])}'
    kml_file = f's3://{PROJECT_BUCKET}/{kml_key}'
    db_file = "/tmp/is2gt.db"
    print(f'Reading ground track from {kml_file}')
    ground_track = read_ground_track(boto3.client('s3').get_object(Bucket=PROJECT_BUCKET, Key=kml_key)['Body'].read())
    # creating database
    print(f'Creating duckdb database {db_file} from {kml_file}')
    if os.path.exists(db_file):
        os.remove(db_file)
    db = duckdb.connect(db_file)
    db.execute("""
        LOAD spatial;
        SET TimeZone = 'UTC';
    """)
    db.register("ground_track", ground_track)
    db.execute("""
        CREATE TABLE is2gtdb AS
        SELECT
            ST_Point(lon, lat) AS geometry,
            CAST(time AS TIMESTAMP) AS time
        FROM ground_track
        ORDER BY time;
    """)
    db.unregister("ground_track")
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
        "source", kml_file,
        "generated", generated.isoformat(),
        "environment_version", ENVIRONMENT_VERSION,
    ])
    db.close()
    # upload database (named so that build_manifest picks it up as the latest database)
    print(f'Uploading {db_file} to s3://{PROJECT_BUCKET}/{s3_key}')
    boto3.client('s3').upload_file(db_file, PROJECT_BUCKET, s3_key)
    # clean up local files (/tmp persists across invocations of a warm lambda)
    os.remove(db_file)
    return {"source": kml_file, "db": f's3://{PROJECT_BUCKET}/{s3_key}'}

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
        "legacy": legacy_api,
        "info": lambda event, db: {}
    })
