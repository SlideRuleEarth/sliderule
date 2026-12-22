import os
import re
import boto3
import duckdb
import traceback

# ###############################
# Environment
# ###############################

STACK_NAME = os.environ.get("STACK_NAME")
DOMAIN = os.environ.get("DOMAIN")
PROJECT_BUCKET = os.environ.get("PROJECT_BUCKET")
PROJECT_FOLDER = os.environ.get("PROJECT_FOLDER")
ENVIRONMENT_VERSION = os.environ.get('ENVIRONMENT_VERSION')
MANIFEST_TABLE = os.environ.get("MANIFEST_TABLE")

# ###############################
# Globals
# ###############################

CATALOG = {
    'atl03r7': {
        'format': 'db',
        'spatial': False,
    },
    'atl13r7': {
        'format': 'db',
        'spatial': True,
    },
    'atl24r3': {
        'format': 'db',
        'spatial': True,
    },
    'casals1b': {
        'format': 'db',
        'spatial': True,
    },
    'is2gt': {
        'format': 'db',
        'spatial': True,
    },
    '3dep': {
        'format': 'db',
        'spatial': True,
    },
}

# ###############################
# Cached
# ###############################

_filename = None
_database = None
_metadata = None

_dynamodb = boto3.resource('dynamodb')
_manifest = _dynamodb.Table(MANIFEST_TABLE)

# ###############################
# Support Functions
# ###############################

def read_manifest(key):
    global _manifest
    response = _manifest.get_item(Key={"id": key})
    item = response.get("Item", {})
    if response["ResponseMetadata"]["HTTPStatusCode"] != 200:
        raise RuntimeError(f"Failed to load {key}: {response}")
    if "value" not in item:
        raise RuntimeError(f"Missing {key}")
    return item["value"]

def open_database(product, with_spatial=False):
    global _filename, _database, _metadata
    filename = read_manifest(product)
    if not _database or filename != _filename:
        if _database: _database.close()
        _database = duckdb.connect(filename, read_only=True)
        if CATALOG[product]["spatial"]: _database.execute("LOAD spatial;")
        _metadata = dict(_database.execute("SELECT key, value FROM metadata").fetchall())
        _filename = filename # successfully switched over
    return _database, _metadata

def lambda_handler(event, product, routes):
    response = {}
    try:
        db, meta = open_database(product)
        response['meta'] = meta
        response['result'] = routes[event["action"]](event, db)
    except Exception as e:
        traceback.print_exc()
        response |= {'error': 'unhandled exception', 'error_description': f'{e}'}
    return response

# ###############################
# Gateway API Functions
# ###############################

def discover_manifest():
    # list all files directly under the ams folder
    s3 = boto3.client('s3')
    prefix = f'{PROJECT_FOLDER}/ams/'
    filenames = []
    for page in s3.get_paginator('list_objects_v2').paginate(Bucket=PROJECT_BUCKET, Prefix=prefix, Delimiter='/'):
        filenames += [obj['Key'][len(prefix):] for obj in page.get('Contents', [])]
    # find latest file for each catalog entry
    manifest = {}
    for key, entry in CATALOG.items():
        pattern = re.compile(rf'{re.escape(key)}-\d{{4}}(-\d{{2}}){{5}}\.{re.escape(entry["format"])}')
        matches = [filename for filename in filenames if pattern.fullmatch(filename)]
        if len(matches) == 0:
            print(f'No file found for {key}')
            continue
        manifest[key] = f's3://{PROJECT_BUCKET}/{prefix}{max(matches)}' # timestamp format sorts chronologically
    return manifest

def build_manifest_gateway_api(event):
    manifest = discover_manifest()
    for key, value in manifest.items():
        _manifest.put_item(Item={"id": key, "value": value})
    return manifest
