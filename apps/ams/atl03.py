import os
import boto3
import duckdb
from datetime import datetime, timezone
from ams import *

# ###############################
# Gateway API Functions
# ###############################

def generate_gateway_api(event):
    generated = datetime.now(timezone.utc)
    s3_key = f'{PROJECT_FOLDER}/ams/atl03r7-{generated.strftime("%Y-%m-%d-%H-%M-%S")}.db'
    # reading input (only a filename is taken from the request, so the csv can only come from the ams folder)
    csv_file = f's3://{PROJECT_BUCKET}/{PROJECT_FOLDER}/ams/atl03/{os.path.basename(event["csv_file"])}'
    db_file = "/tmp/atl03.db"
    # creating database
    print(f'Creating duckdb database {db_file} from {csv_file}')
    if os.path.exists(db_file):
        os.remove(db_file)
    db = duckdb.connect(db_file)
    db.execute("""
        CREATE TABLE "atl03db" AS
        SELECT granule, beam, shift_N_m, shift_E_m, shift_U_m
        FROM read_csv(?, header = true, types = {'shift_N_m': 'DOUBLE', 'shift_E_m': 'DOUBLE', 'shift_U_m': 'DOUBLE'})
        ORDER BY granule, beam;
    """, [csv_file])
    db.execute('CREATE INDEX idx_granule ON "atl03db"(granule);') # separate execute: parameters bind to the last statement of a multi-statement string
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
    granule = "ATL03" + event["granule"][5:36] + ".h5" # best effort conversion to ATL03 granule name
    # match on everything up to the revision: the other products of a pass can carry a different revision than its ATL03 granule
    rows = []
    if len(granule) == 39: # a full granule name, so the first 34 characters end at the release
        rows = db.sql("""
            SELECT granule, beam, shift_N_m, shift_E_m, shift_U_m
            FROM atl03db
            WHERE starts_with(granule, ?)
        """, params=[granule[:34]]).to_arrow_table().to_pylist()
    # the requested revision wins; otherwise the latest revision of the pass in the table
    granules = {row["granule"] for row in rows}
    match = granule if granule in granules else max(granules, default=None)
    response = {}
    for row in rows:
        if row["granule"] == match and None not in (row["shift_N_m"], row["shift_E_m"], row["shift_U_m"]):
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
    return lambda_handler(event, "atl03r7", {
        "query": query_api,
        "info": lambda event, db: {}
    })
