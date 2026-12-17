import os
import re
import boto3
import botocore
import duckdb
import dbutils
import numpy as np
import pyarrow as pa
import shutil
import tempfile
import urllib.request
import zipfile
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
    # timestamped points have descriptions of "RGT <n>\nDD-Mon-YYYY HH:MM:SS\nDOY <n>\nCycle <n>",
    # where the time is left out at midnight (as matlab's datestr does)
    anchors = []
    for placemark in root.iterfind(".//kml:Placemark", KML_NS):
        point = placemark.find("kml:Point/kml:coordinates", KML_NS)
        if point is None:
            continue
        xy = coordinates(point.text)[0]
        if xy not in vertex:
            raise RuntimeError(f'timestamped point {xy} is not on the ground track')
        description = placemark.find("kml:description", KML_NS).text.splitlines()
        timestamp = description[1].strip()
        time = np.datetime64(datetime.strptime(timestamp, "%d-%b-%Y %H:%M:%S" if " " in timestamp else "%d-%b-%Y"), "s")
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
# Cycle Zip Files
#
#   Each cycle's ground tracks are published by NASA as a zip file of kml files, one per
#   reference ground track; the zip files are kept in the is2gt subfolder of the ams folder
# ###############################

MAX_CYCLES = 3
CYCLE_ZIP = re.compile(r'IS2_RGTs_cycle([1-9]\d*)_date_time\.zip')
NASA_URL = "https://icesat-2.gsfc.nasa.gov/sites/default/files/page_files/IS2_RGTs_cycle{}_date_time.zip"
NASA_TIMEOUT = 60 # seconds without a response before the fetch is abandoned

def cycle_prefix():
    return f'{PROJECT_FOLDER}/ams/is2gt/'

def cycle_key(cycle):
    return f'{cycle_prefix()}IS2_RGTs_cycle{cycle}_date_time.zip'

def latest_cycle(s3):
    cycles = []
    for page in s3.get_paginator('list_objects_v2').paginate(Bucket=PROJECT_BUCKET, Prefix=cycle_prefix(), Delimiter='/'):
        for obj in page.get('Contents', []):
            match = CYCLE_ZIP.fullmatch(obj['Key'][len(cycle_prefix()):])
            if match:
                cycles.append(int(match[1]))
    if len(cycles) == 0:
        raise RuntimeError(f'no cycle zip files in s3://{PROJECT_BUCKET}/{cycle_prefix()}')
    return max(cycles)

def download_cycle(s3, cycle, zip_file):
    print(f'Downloading s3://{PROJECT_BUCKET}/{cycle_key(cycle)}')
    try:
        s3.download_file(PROJECT_BUCKET, cycle_key(cycle), zip_file)
    except botocore.exceptions.ClientError as e:
        raise RuntimeError(f'unable to download cycle {cycle} from s3://{PROJECT_BUCKET}/{cycle_key(cycle)}: {e}')

def fetch_cycle(cycle, zip_file):
    """
    Fetch the zip file of a cycle from NASA; returns whether it was fetched
    """
    url = NASA_URL.format(cycle)
    print(f'Fetching {url}')
    try:
        with urllib.request.urlopen(url, timeout=NASA_TIMEOUT) as response, open(zip_file, "wb") as f:
            shutil.copyfileobj(response, f)
    except OSError as e: # includes the HTTPError of an unpublished cycle, and timeouts
        print(f'Unable to fetch cycle {cycle}: {e}')
        fetched = False
    else:
        # a page that is not the zip file must not be uploaded as the cycle
        fetched = zipfile.is_zipfile(zip_file)
        if not fetched:
            print(f'Unable to fetch cycle {cycle}: {url} is not a zip file')
    if not fetched and os.path.exists(zip_file):
        os.remove(zip_file)
    return fetched

def read_cycle(zip_file, work_dir):
    """
    Unzip a cycle (deleting the zip file to save space) and read the ground track of every
    kml file in it; the names and directory structure inside the zip file are not fixed, so
    every directory in it is searched. A kml file that cannot be read is left out, leaving a
    gap of its reference ground track in the cycle; returns the ground tracks that were read,
    and the path within the zip file of each kml file that was not along with why
    """
    tables = []
    unreadable = {}
    with tempfile.TemporaryDirectory(dir=work_dir) as kml_dir:
        with zipfile.ZipFile(zip_file) as z:
            z.extractall(kml_dir)
        os.remove(zip_file)
        for root, dirnames, filenames in os.walk(kml_dir):
            # zip files made on a mac carry a __MACOSX directory of "._" resource forks named
            # after each file, which have the .kml extension but are not kml
            dirnames[:] = sorted(dirname for dirname in dirnames if dirname != "__MACOSX")
            for filename in sorted(filenames):
                if filename.lower().endswith(".kml") and not filename.startswith("._"):
                    path = os.path.join(root, filename)
                    try:
                        with open(path, "rb") as f:
                            tables.append(read_ground_track(f.read()))
                    except Exception as e:
                        unreadable[os.path.relpath(path, kml_dir)] = f'{e}'
    if len(tables) == 0:
        raise RuntimeError(f'no readable kml files in cycle ({len(unreadable)} unreadable)')
    return tables, unreadable

def resolve_cycles(cycles, s3, work_dir):
    """
    Returns the cycles to generate the database from; when none are requested, they are the
    latest cycle in s3 and the cycle after it, which is fetched from NASA into the work directory
    and uploaded to s3, or the cycle before it when the cycle after it is not yet published
    """
    if not isinstance(cycles, list) or len(cycles) > MAX_CYCLES:
        raise RuntimeError(f'cycles must be a list of at most {MAX_CYCLES} cycle numbers')
    if any(type(cycle) is not int or cycle < 1 for cycle in cycles):
        raise RuntimeError(f'cycles must be positive integers: {cycles}')
    if len(set(cycles)) != len(cycles):
        raise RuntimeError(f'cycles must not repeat: {cycles}')
    if len(cycles) > 0:
        return cycles
    latest = latest_cycle(s3)
    if fetch_cycle(latest + 1, os.path.join(work_dir, f'cycle{latest + 1}.zip')):
        print(f'Uploading cycle {latest + 1} to s3://{PROJECT_BUCKET}/{cycle_key(latest + 1)}')
        s3.upload_file(os.path.join(work_dir, f'cycle{latest + 1}.zip'), PROJECT_BUCKET, cycle_key(latest + 1))
        return [latest, latest + 1]
    return [latest - 1, latest] if latest > 1 else [latest]

# ###############################
# Gateway API Functions
# ###############################

def generate_gateway_api(event):
    generated = datetime.now(timezone.utc)
    s3_key = f'{PROJECT_FOLDER}/ams/is2gt-{generated.strftime("%Y-%m-%d-%H-%M-%S")}.db'
    db_file = "/tmp/is2gt.db"
    s3 = boto3.client('s3')
    # reading the ground tracks of each cycle (a fetched cycle is already in the work directory);
    # a kml file that cannot be read is skipped, as is a cycle that cannot be downloaded,
    # unzipped, or has no kml file that can be read, and the database is generated from the rest
    with tempfile.TemporaryDirectory(dir="/tmp") as work_dir:
        requested = resolve_cycles(event.get("cycles", []), s3, work_dir)
        cycles = []
        skipped = []
        tables = []
        for cycle in requested:
            zip_file = os.path.join(work_dir, f'cycle{cycle}.zip')
            try:
                if not os.path.exists(zip_file):
                    download_cycle(s3, cycle, zip_file)
                print(f'Reading ground tracks of cycle {cycle}')
                cycle_tables, unreadable = read_cycle(zip_file, work_dir)
            except Exception as e:
                print(f'Skipping cycle {cycle}: {e}')
                skipped.append({"cycle": cycle, "error": f'{e}'})
                continue
            for file, error in unreadable.items():
                print(f'Skipping {file} of cycle {cycle}: {error}')
                skipped.append({"cycle": cycle, "file": file, "error": error})
            tables += cycle_tables
            cycles.append(cycle)
    if len(cycles) == 0:
        raise RuntimeError(f'none of cycles {requested} could be read: {skipped}')
    ground_track = pa.concat_tables(tables)
    del tables
    source = ",".join(f's3://{PROJECT_BUCKET}/{cycle_key(cycle)}' for cycle in cycles)
    # creating database
    print(f'Creating duckdb database {db_file} from {len(ground_track)} points of cycles {cycles}')
    if os.path.exists(db_file):
        os.remove(db_file)
    db = duckdb.connect(db_file)
    db.execute("""
        LOAD spatial;
        SET TimeZone = 'UTC';
        SET memory_limit = '2GB'; -- leaves room in the gateway lambda for the ground tracks; the rtree index needs more than 1 GB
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
    del ground_track
    db.execute("""
        CREATE INDEX idx_time ON is2gtdb(time);
        CREATE INDEX idx_geom ON is2gtdb USING RTREE(geometry);
    """)
    # adding metadata
    print(f'Adding metadata')
    db.execute("""
        CREATE TABLE metadata (key VARCHAR PRIMARY KEY, value VARCHAR);
        INSERT INTO metadata VALUES (?, ?), (?, ?), (?, ?), (?, ?), (?, ?)
        """, [
        "source", source,
        "cycles", ",".join(str(cycle) for cycle in cycles),
        "skipped", str(len(skipped)), # only the count, since the metadata is returned with every query
        "generated", generated.isoformat(),
        "environment_version", ENVIRONMENT_VERSION,
    ])
    db.close()
    # upload database (named so that build_manifest picks it up as the latest database)
    print(f'Uploading {db_file} to s3://{PROJECT_BUCKET}/{s3_key}')
    boto3.client('s3').upload_file(db_file, PROJECT_BUCKET, s3_key)
    # clean up local files (/tmp persists across invocations of a warm lambda)
    os.remove(db_file)
    return {"source": source, "db": f's3://{PROJECT_BUCKET}/{s3_key}', "skipped": skipped}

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
