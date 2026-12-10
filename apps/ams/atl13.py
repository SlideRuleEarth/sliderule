import duckdb
import dbutils
from ams import *

# ###############################
# Cached
# ###############################

# open database
db = duckdb.connect(ATL13_DB, read_only=True)
db.execute("LOAD spatial;")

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
    state = {'WHERE': False}
    name_filter = dbutils.get_icesat2_name_filter(data)
    if name_filter or ("poly" in data) or ("begin_time" in data):
        return db.execute(f"""
            SELECT granule
            FROM atl13granules
            {dbutils.build_name_filter(state, name_filter)}
            {dbutils.build_polygon_query(state, data)}
            {dbutils.build_time_query(state, data)}
        """).fetchnumpy()["granule"]
    else:
        return None

# ###############################
# API Functions
# ###############################

def query_api(event):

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
    return lambda_handler(event, ATL13_DB, {
        "query": query_api
    })
