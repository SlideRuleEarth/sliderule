import os
import json
import shutil
import boto3
import duckdb
import pyarrow
import dbutils
from datetime import datetime, timezone
from ams import *

# ###############################
# Gateway API Functions
# ###############################

def generate_gateway_api(event):
    """
    For the code used to generate the input files, see:
        - targets/atl13/scripts/atl13_gen_mappings.py (mappings json)
        - targets/atl13/scripts/atl13_gen_granules.py (granules csv)
    """
    generated = datetime.now(timezone.utc)
    s3 = boto3.client('s3')
    prefix = f'{PROJECT_FOLDER}/ams/'
    s3_key = f'{prefix}atl13r7-{generated.strftime("%Y-%m-%d-%H-%M-%S")}.db'
    # inputs (only filenames are taken from the request, so the files can only come from the ams folder)
    shapefile = os.path.basename(event["shapefile"])
    mappings_file = os.path.basename(event["mappings"])
    granules_file = f's3://{PROJECT_BUCKET}/{prefix}atl13/{os.path.basename(event["granules"])}'
    work_dir = "/tmp/atl13"
    db_file = "/tmp/atl13.db"
    # download shapefile along with its sidecar files (.dbf, .shx, .prj, ...)
    if os.path.exists(work_dir):
        shutil.rmtree(work_dir)
    os.makedirs(work_dir)
    stem = os.path.splitext(shapefile)[0]
    response = s3.list_objects_v2(Bucket=PROJECT_BUCKET, Prefix=f'{prefix}{stem}.', Delimiter='/')
    for obj in response.get('Contents', []):
        print(f'Downloading s3://{PROJECT_BUCKET}/{obj["Key"]}')
        s3.download_file(PROJECT_BUCKET, obj["Key"], f'{work_dir}/{os.path.basename(obj["Key"])}')
    # read refid and granule mappings into arrow tables
    print(f'Loading ATL13 mappings s3://{PROJECT_BUCKET}/{prefix}{mappings_file}')
    mappings = json.loads(s3.get_object(Bucket=PROJECT_BUCKET, Key=f'{prefix}{mappings_file}')['Body'].read())
    refid_mappings = pyarrow.table({
        "refid": pyarrow.array([int(k) for k in mappings["refids"].keys()], pyarrow.int64()),
        "granules": pyarrow.array(list(mappings["refids"].values()), pyarrow.list_(pyarrow.int64()))
    })
    granule_mappings = pyarrow.table({
        "ids": pyarrow.array([int(k) for k in mappings["granules"].keys()], pyarrow.int64()),
        "granules": pyarrow.array(list(mappings["granules"].values()), pyarrow.string())
    })
    del mappings
    # creating database
    print(f'Creating duckdb database {db_file}')
    if os.path.exists(db_file):
        os.remove(db_file)
    db = duckdb.connect(db_file)
    db.execute("""
        LOAD spatial;
        SET TimeZone = 'UTC';
        SET memory_limit = '2GB'; -- leaves room in the gateway lambda for the parsed mappings; the rtree index needs more than 1 GB
    """)
    db.register("refid_mappings", refid_mappings)
    db.register("granule_mappings", granule_mappings)
    # refids table: water body mask with the ids of the granules that cross each water body
    print(f'Writing refid table from {shapefile}')
    db.execute("""
        CREATE TABLE atl13refids AS
        SELECT
            mask.* EXCLUDE (OGC_FID, geom) REPLACE (CAST(mask.ATL13refID AS BIGINT) AS ATL13refID),
            CAST(mask.geom AS GEOMETRY) AS geometry,
            refid_mappings.granules
        FROM ST_Read(?) AS mask
        LEFT JOIN refid_mappings ON refid_mappings.refid = CAST(mask.ATL13refID AS BIGINT)
        ORDER BY ATL13refID;
    """, [f'{work_dir}/{shapefile}'])
    shutil.rmtree(work_dir) # free /tmp space for the rest of the database
    db.execute("CREATE INDEX idx_refids_geom ON atl13refids USING RTREE(geometry);")
    # granules table: footprint and begin time of each granule
    print(f'Writing granule table from {granules_file}')
    db.execute("""
        CREATE TABLE atl13granules AS
        SELECT
            granule,
            count,
            ST_GeomFromText(geometry) AS geometry,
            CAST(begin_time AS TIMESTAMP) AS begin_time
        FROM read_csv(?, header = true, types = {'granule': 'VARCHAR', 'count': 'BIGINT', 'geometry': 'VARCHAR', 'begin_time': 'VARCHAR'})
        ORDER BY begin_time;
    """, [granules_file])
    db.execute("""
        CREATE INDEX idx_begin_time ON atl13granules(begin_time);
        CREATE INDEX idx_granules ON atl13granules(granule);
        CREATE INDEX idx_granules_geom ON atl13granules USING RTREE(geometry);
    """)
    # granule ids table: granule name of each granule id
    print(f'Writing granule ids table')
    db.execute("""
        CREATE TABLE atl13gids AS
        SELECT ids, granules
        FROM granule_mappings
        ORDER BY ids;
        CREATE INDEX idx_gids ON atl13gids(ids);
    """)
    db.unregister("refid_mappings")
    db.unregister("granule_mappings")
    # adding metadata
    print(f'Adding metadata')
    db.execute("""
        CREATE TABLE metadata (key VARCHAR PRIMARY KEY, value VARCHAR);
        INSERT INTO metadata VALUES (?, ?), (?, ?), (?, ?), (?, ?), (?, ?)
        """, [
        "source_shapefile", f's3://{PROJECT_BUCKET}/{prefix}{shapefile}',
        "source_mappings", f's3://{PROJECT_BUCKET}/{prefix}{mappings_file}',
        "source_granules", granules_file,
        "generated", generated.isoformat(),
        "environment_version", ENVIRONMENT_VERSION,
    ])
    db.close()
    # upload database (named so that build_manifest picks it up as the latest database)
    print(f'Uploading {db_file} to s3://{PROJECT_BUCKET}/{s3_key}')
    s3.upload_file(db_file, PROJECT_BUCKET, s3_key)
    # clean up local files (/tmp persists across invocations of a warm lambda)
    os.remove(db_file)
    return {
        "source": {
            "shapefile": f's3://{PROJECT_BUCKET}/{prefix}{shapefile}',
            "mappings": f's3://{PROJECT_BUCKET}/{prefix}{mappings_file}',
            "granules": granules_file
        },
        "db": f's3://{PROJECT_BUCKET}/{s3_key}'
    }

# ###############################
# Local Functions
# ###############################

#
# Query by Reference ID
#
def _query_by_refid(db, data):
    refid = data.get('refid') # reference id
    granules = refid and db.execute(f"""
        WITH ids AS (
            SELECT UNNEST(granules) AS gid
            FROM atl13refids
            WHERE ATL13refID = $1
        )
        SELECT g.granules
        FROM ids
        JOIN atl13gids g ON g.ids = ids.gid
    """, [refid]).fetchnumpy()["granules"]
    return refid, granules

#
# Query by Lake Name
#
def _query_by_name(db, data):
    name = data.get('name') # lake name
    table = name and db.execute(f"""
        WITH ids AS (
            SELECT UNNEST(granules) AS gid, ATL13refID
            FROM atl13refids
            WHERE Lake_name == $1
        )
        SELECT ids.ATL13refID, g.granules
        FROM ids
        JOIN atl13gids g ON g.ids = ids.gid
    """, [name]).fetchnumpy()
    if table and len(table["ATL13refID"]) > 0 and (table["ATL13refID"] == table["ATL13refID"][0]).all():
        return table["ATL13refID"][0], table["granules"]
    else:
        return None, None

#
# Query by Containing Coordinate
#
def _query_by_coord(db, data):
    coord = data.get('coord') # coordinate contained in lake
    table = coord and db.execute(f"""
        WITH ids AS (
            SELECT UNNEST(granules) AS gid, ATL13refID
            FROM atl13refids
            WHERE ST_Contains(geometry, ST_Point($1, $2))
        )
        SELECT ids.ATL13refID, g.granules
        FROM ids
        JOIN atl13gids g ON g.ids = ids.gid
    """, [coord['lon'], coord['lat']]).fetchnumpy()
    if table and len(table["ATL13refID"]) > 0 and (table["ATL13refID"] == table["ATL13refID"][0]).all():
        return table["ATL13refID"][0], table["granules"]
    else:
        return None, None

#
# Query Multiple Lakes
#
def _query_multiple(db, data):
    state = dbutils.query_state()
    name_filter = dbutils.get_icesat2_name_filter(data)
    if name_filter or ("poly" in data) or ("t0" in data) or ("t1" in data):
        return db.execute(f"""
            SELECT granule
            FROM atl13granules
            {dbutils.build_name_filter(state, name_filter)}
            {dbutils.build_polygon_query(state, data)}
            {dbutils.build_time_query(state, data)}
        """, state['params']).fetchnumpy()["granule"]
    else:
        return None

# ###############################
# API Functions
# ###############################

def query_api(event, db):

    # perform single lake query
    for query in [_query_by_refid, _query_by_name, _query_by_coord]:
        lake_refid, lake_granules = query(db, event)
        if lake_refid: break # lake has been found

    # perform general query
    global_granules = _query_multiple(db, event)

    # combine granule results
    if (global_granules is not None) and (lake_granules is not None):
        granules = list(set(global_granules) & set(lake_granules))
    elif (global_granules is not None):
        granules = global_granules.tolist()
    elif (lake_granules is not None):
        granules = lake_granules.tolist()
    else:
        granules = []

    # set reference id
    refid = int(lake_refid) if lake_refid is not None else None

    # return response
    return {
        "hits": len(granules),
        "refid": refid,
        "granules": granules
    }

# ###############################
# Lambda
# ###############################

def lambda_main(event, context):
    return lambda_handler(event, "atl13r7", {
        "query": query_api,
        "info": lambda event, db: {}
    })
