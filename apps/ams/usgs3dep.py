import os
import json
import boto3
import urllib.request
import duckdb
import dbutils
from ams import *
from datetime import datetime, date, timezone

# ###############################
# Constants
# ###############################

CATALOG_RELEASES_URL = "https://api.github.com/repos/uw-cryo/stac-3dep-1m/releases/latest"
CATALOG_ASSET_NAME = "catalog.parquet"

# ###############################
# Gateway API Functions
# ###############################

def generate_gateway_api(event):
    db_file = "/tmp/3dep.db"
    generated = datetime.now(timezone.utc)
    s3_key = f'{PROJECT_FOLDER}/ams/3dep-{generated.strftime("%Y-%m-%d-%H-%M-%S")}.db'
    # find latest release of catalog
    with urllib.request.urlopen(CATALOG_RELEASES_URL) as response:
        release = json.load(response)
    asset = next(a for a in release["assets"] if a["name"] == CATALOG_ASSET_NAME)
    input_parquet_file = f'/tmp/3dep_catalog_{release["tag_name"]}.parquet'
    # download catalog
    print(f'Downloading {asset["browser_download_url"]} to {input_parquet_file}')
    urllib.request.urlretrieve(asset["browser_download_url"], input_parquet_file)
    # create duckdb database file (geoparquet geometry column is read natively as GEOMETRY)
    print(f'Creating duckdb database {db_file}')
    if os.path.exists(db_file): os.remove(db_file)
    db = duckdb.connect(db_file)
    db.execute(f"""
        LOAD spatial;
        SET TimeZone = 'UTC';
        CREATE TABLE "3depdb" AS
        SELECT
            id,
            "proj:transform",
            assets,
            collection,
            "proj:code",
            "proj:bbox",
            "proj:shape",
            bbox,
            CAST(geometry AS GEOMETRY) AS geometry,
            CAST(start_datetime AS TIMESTAMP) AS start_datetime,
            CAST(end_datetime AS TIMESTAMP) AS end_datetime
        FROM read_parquet('{input_parquet_file}');
        CREATE INDEX idx_id ON "3depdb"(id);
        CREATE INDEX idx_geom ON "3depdb" USING RTREE(geometry);
    """)
    # adding metadata
    print(f'Adding metadata')
    db.execute("""
        CREATE TABLE metadata (key VARCHAR PRIMARY KEY, value VARCHAR);
        INSERT INTO metadata VALUES (?, ?), (?, ?), (?, ?), (?, ?)
        """, [
        "release", release["tag_name"],
        "source", asset["browser_download_url"],
        "generated", generated.isoformat(),
        "environment_version", ENVIRONMENT_VERSION,
    ])
    db.close()
    # upload database (named so that build_manifest picks it up as the latest database)
    print(f'Uploading {db_file} to s3://{PROJECT_BUCKET}/{s3_key}')
    boto3.client('s3').upload_file(db_file, PROJECT_BUCKET, s3_key)
    # clean up local files (/tmp persists across invocations of a warm lambda)
    os.remove(input_parquet_file)
    os.remove(db_file)
    return {"release": release["tag_name"], "db": f's3://{PROJECT_BUCKET}/{s3_key}'}

# ###############################
# API Functions
# ###############################

def query_api(event, db):
    state = dbutils.query_state()
    table = db.execute(f"""
        SELECT *
        FROM "3depdb"
        {dbutils.build_time_query(state, event, "start_datetime")}
        {dbutils.build_polygon_query(state, event)}
    """, state['params']).to_arrow_table()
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

def info_api(event, db):
    table = db.execute("""
        SELECT *
        FROM "3depdb"
        WHERE id == ?
    """, [event["id"]]).to_arrow_table().slice(0, 1)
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
    return lambda_handler(event, "3dep", {
        "query": query_api,
        "info": info_api
    })
