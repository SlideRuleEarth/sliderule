import os
import traceback

# ###############################
# Environment
# ###############################

STACK_NAME = os.environ.get("STACK_NAME")
DOMAIN = os.environ.get("DOMAIN")
PROJECT_BUCKET = os.environ.get("PROJECT_BUCKET")
PROJECT_FOLDER = os.environ.get("PROJECT_FOLDER")
PROJECT_PUBLIC_BUCKET = os.environ.get("PROJECT_PUBLIC_BUCKET")
ENVIRONMENT_VERSION = os.environ.get('ENVIRONMENT_VERSION')

# ###############################
# Globals
# ###############################

ATL03_DB = f's3://{PROJECT_BUCKET}/{PROJECT_FOLDER}/ams/atl03.db'
ATL13_DB = f's3://{PROJECT_BUCKET}/{PROJECT_FOLDER}/ams/atl13r7.db'
ATL24_DB = f's3://{PROJECT_BUCKET}/{PROJECT_FOLDER}/ams/atl24r3.db'
USGS3DEP_DB = f's3://{PROJECT_BUCKET}/{PROJECT_FOLDER}/ams/3dep.db'
CASALS1B_DB = f's3://{PROJECT_BUCKET}/{PROJECT_FOLDER}/ams/casals1b.db'
CASALS1B_SEARCH_MASK = f's3://{PROJECT_BUCKET}/{PROJECT_FOLDER}/ams/casals1b.geojson'
IS2GT_DB = f's3://{PROJECT_BUCKET}/{PROJECT_FOLDER}/ams/is2gt.db'

# ###############################
# Helper Functions
# ###############################

def lambda_handler(event, db, routes):

    # initialize
    response = {
        "envver": ENVIRONMENT_VERSION,
        "db": db
    }

    # route action to api
    try:
        response["result"] = routes[event["action"]](event)
    except Exception as e:
        traceback.print_exc()
        response |= {'error': 'unhandled exception', 'error_description': f'{e}'}

    # return response
    return response
