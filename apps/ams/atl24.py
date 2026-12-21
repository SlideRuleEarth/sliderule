import os
import boto3
import duckdb
import pyarrow.compute
import dbutils
from datetime import datetime, timezone
from ams import *

# ###############################
# Gateway API Functions
# ###############################

def generate_gateway_api(event):
    """
    For the code used to generate the input csv files to this function, see:
        - targets/atl24/scripts/stat_atl24r3.py
        - targets/atl24/scripts/summarize_stats.py
    """
    generated = datetime.now(timezone.utc)
    s3_key = f'{PROJECT_FOLDER}/ams/atl24r3-{generated.strftime("%Y-%m-%d-%H-%M-%S")}.db'
    # reading input (only a filename is taken from the request, so the csv can only come from the ams folder; may be gzipped)
    csv_file = f's3://{PROJECT_BUCKET}/{PROJECT_FOLDER}/ams/atl24/{os.path.basename(event["csv_file"])}'
    db_file = "/tmp/atl24.db"
    # creating database
    print(f'Creating duckdb database {db_file} from {csv_file}')
    if os.path.exists(db_file):
        os.remove(db_file)
    db = duckdb.connect(db_file)
    db.execute("""
        LOAD spatial;
        SET TimeZone = 'UTC';
    """)
    db.execute("""
        CREATE TABLE atl24db AS
        WITH collection AS (
            SELECT *, regexp_split_to_array(trim(polygon), '\\s+') AS coords -- polygon string is "lon lat lon lat ..." (x y order)
            FROM read_csv(?, header = true, types = {'polygon': 'VARCHAR', 'begin_time': 'VARCHAR', 'end_time': 'VARCHAR'})
        )
        SELECT
            beam,
            class_bathymetry,
            bathy_depth_mean,
            bathy_depth_min,
            bathy_depth_max,
            regexp_replace(name, '\\.parquet$', '.h5') AS name,
            season,
            CAST(begin_time AS TIMESTAMP) AS begin_time,
            CAST(end_time AS TIMESTAMP) AS end_time,
            ST_GeomFromText('POLYGON((' || array_to_string(list_transform(range(1, len(coords), 2), lambda i: coords[i] || ' ' || coords[i + 1]), ', ') || '))') AS geometry
        FROM collection
        ORDER BY begin_time;
    """, [csv_file])
    db.execute("""
        CREATE INDEX idx_begin_time ON atl24db(begin_time);
        CREATE INDEX idx_geom ON atl24db USING RTREE(geometry);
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
    name_filter = dbutils.get_icesat2_name_filter(event)
    state = dbutils.query_state()
    table = db.sql(f"""
        SELECT name
        FROM atl24db
        {dbutils.build_time_query(state, event)}
        {dbutils.build_matching_query(state, event, "season", "season")}
        {dbutils.build_range_query(state, event, "class_bathymetry", "photons0", "photons1")}
        {dbutils.build_range_query(state, event, "bathy_depth_mean", "meandepth0", "meandepth1")}
        {dbutils.build_range_query(state, event, "bathy_depth_min", "mindepth0", "mindepth1")}
        {dbutils.build_range_query(state, event, "bathy_depth_max", "maxdepth0", "maxdepth1")}
        {dbutils.build_name_filter(state, name_filter, "name")}
        {dbutils.build_polygon_query(state, event)}
    """, params=state['params']).to_arrow_table()
    hits = len(table)
    granules_column = table.column("name")
    unique_granules = pyarrow.compute.unique(granules_column)
    return {"hits": hits, "granules":unique_granules.to_pylist()}

def granule_api(event, db):
    table = db.sql("""
        SELECT beam, season, class_bathymetry, bathy_depth_mean, bathy_depth_min, bathy_depth_max, begin_time
        FROM atl24db
        WHERE name = ?
    """, params=[event["name"]]).to_arrow_table()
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
    return lambda_handler(event, "atl24r3", {
        "query": query_api,
        "granule": granule_api,
        "info": lambda event, db: {}
    })
