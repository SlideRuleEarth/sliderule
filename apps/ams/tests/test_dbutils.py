import pytest
import atl24
import dbutils

# a value that widens the query to every row if it is formatted into the sql
INJECTION = "' OR TRUE OR '' = '"

# #######################
# Build Functions
#
#   Each value from the request must reach duckdb only as a parameter, so none of it may
#   appear in the sql that is built.
# #######################

def test_where_and():
    state = dbutils.query_state()
    sql = dbutils.build_time_query(state, {"t0": "2020-01-01"}) + "\n" + dbutils.build_matching_query(state, {"season": 1}, "season", "season")
    assert sql.split() == ["WHERE", "begin_time", ">=", "$t0", "AND", "season", "==", "$season"]
    assert state["params"] == {"t0": "2020-01-01", "season": 1}

def test_no_filters():
    state = dbutils.query_state()
    assert dbutils.build_time_query(state, {}) == ""
    assert dbutils.build_polygon_query(state, {}) == ""
    assert dbutils.build_radius_query(state, {}) == ""
    assert dbutils.build_name_filter(state, None) == ""
    assert dbutils.build_range_query(state, {}, "class_bathymetry", "photons0", "photons1") == ""
    assert dbutils.build_matching_query(state, {}, "season", "season") == ""
    assert state == dbutils.query_state()

def test_time_query():
    for parms, names in [({"t0": INJECTION, "t1": INJECTION}, ["t0", "t1"]), ({"t0": INJECTION}, ["t0"]), ({"t1": INJECTION}, ["t1"])]:
        state = dbutils.query_state()
        sql = dbutils.build_time_query(state, parms, "time")
        assert INJECTION not in sql
        assert state["params"] == {name: INJECTION for name in names}

def test_name_filter():
    state = dbutils.query_state()
    sql = dbutils.build_name_filter(state, INJECTION, "name")
    assert INJECTION not in sql
    assert state["params"] == {"name_filter": INJECTION}

def test_range_query():
    for parms in [{"photons0": INJECTION, "photons1": INJECTION}, {"photons0": INJECTION}, {"photons1": INJECTION}]:
        state = dbutils.query_state()
        sql = dbutils.build_range_query(state, parms, "class_bathymetry", "photons0", "photons1")
        assert INJECTION not in sql
        assert state["params"] == parms

def test_matching_query():
    state = dbutils.query_state()
    sql = dbutils.build_matching_query(state, {"season": INJECTION}, "season", "season")
    assert INJECTION not in sql
    assert state["params"] == {"season": INJECTION}

def test_polygon_query():
    state = dbutils.query_state()
    poly = [{"lon": 0, "lat": 0}, {"lon": 1, "lat": 0}, {"lon": 1, "lat": 1}, {"lon": 0, "lat": 0}]
    sql = dbutils.build_polygon_query(state, {"poly": poly})
    assert "POLYGON" not in sql
    assert state["params"] == {"poly": "POLYGON((0.0 0.0,1.0 0.0,1.0 1.0,0.0 0.0))"}
    with pytest.raises(ValueError):
        dbutils.build_polygon_query(dbutils.query_state(), {"poly": [{"lon": INJECTION, "lat": 0}]})

def test_radius_query():
    state = dbutils.query_state()
    sql = dbutils.build_radius_query(state, {"lon": -105.0, "lat": 39.5, "r": 2, "u": "km"})
    assert "-105.0" not in sql and "39.5" not in sql and "2000.0" not in sql
    assert state["params"] == {"lon": -105.0, "lat": 39.5, "radius_m": 2000.0}
    with pytest.raises(ValueError):
        dbutils.build_radius_query(dbutils.query_state(), {"lon": INJECTION, "lat": 0, "r": 1})

# #######################
# Queries
#
#   Injected values fail to convert, or match nothing, instead of matching every row.
# #######################

def test_injected_name_filter(query):
    data = query("atl24", {"action": "query", "name_filter": f"%{INJECTION}"})
    assert data["hits"] == 0

def test_injected_time(invoke):
    response = invoke("atl24", {"action": "query", "t0": f"2018-10-14{INJECTION}"})
    assert "error" in response
    assert "result" not in response

def test_injected_number():
    # not allowed by the spec, so invoked without validation; formatted into the sql, these match every row
    response = atl24.lambda_main({"action": "query", "season": "1 OR TRUE"}, None)
    assert "error" in response
    response = atl24.lambda_main({"action": "query", "photons0": "0 OR TRUE"}, None)
    assert "error" in response

def test_injected_polygon():
    # not allowed by the spec, so invoked without validation
    poly = [{"lon": f"0{INJECTION}", "lat": 0}, {"lon": 1, "lat": 0}, {"lon": 1, "lat": 1}, {"lon": 0, "lat": 0}]
    response = atl24.lambda_main({"action": "query", "poly": poly}, None)
    assert "error" in response
