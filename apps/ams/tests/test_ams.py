import pytest
import atl24
import ams
import local

ATL24_GRANULE = {"action": "granule", "name": "ATL24_20181014001920_02350103_007_01_003_01.h5"}
ATL03_QUERY = {"action": "query", "granule": "ATL03_20181014113520_02420106_007_01.h5"}

def test_envelope(invoke):
    response = invoke("atl24", ATL24_GRANULE)
    assert len(response["meta"]) > 0
    assert "result" in response

@pytest.mark.parametrize("function", local.FUNCTIONS)
def test_info(invoke, function):
    # the metadata of the database is returned in meta, and the result is empty
    response = invoke(function, {"action": "info"})
    assert "error" not in response, response
    assert response["result"] == {}
    assert len(response["meta"]) > 0

def test_database_switch(invoke):
    # each function opens its own database, and meta follows the database that was queried
    atl24_meta = invoke("atl24", ATL24_GRANULE)["meta"]
    atl03_meta = invoke("atl03", ATL03_QUERY)["meta"]
    assert atl24_meta != atl03_meta
    assert invoke("atl24", ATL24_GRANULE)["meta"] == atl24_meta

def test_error(invoke):
    # an unknown id is valid to the spec, but the function has no row to return
    response = invoke("usgs3dep", {"action": "tile", "id": "XXXXX"})
    assert response["error"] == "unhandled exception"
    assert "meta" in response
    assert "result" not in response

def test_missing_manifest(invoke, monkeypatch):
    # the database is never opened, so there is no metadata to return
    def read_manifest(key):
        raise RuntimeError(f"Missing {key}")
    monkeypatch.setattr(ams, "read_manifest", read_manifest)
    response = invoke("atl24", ATL24_GRANULE)
    assert response["error"] == "unhandled exception"
    assert response["error_description"] == "Missing atl24r3"
    assert "meta" not in response
    assert "result" not in response

def test_unknown_action():
    # not described by the spec, so invoked without validation
    response = atl24.lambda_main({"action": "unknown"}, None)
    assert response["error"] == "unhandled exception"
    assert "result" not in response
