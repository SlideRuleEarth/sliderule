import atl24
import ams

def test_envelope(invoke):
    response = invoke("atl24", {"action": "info", "name": "ATL24_20181014001920_02350103_007_01_003_01.h5"})
    assert response["envver"] == "v0.0.0-test"
    assert response["db"] == ams.ATL24_DB
    assert "result" in response

def test_error(invoke):
    # an unknown id is valid to the spec, but the function has no row to return
    response = invoke("usgs3dep", {"action": "info", "id": "XXXXX"})
    assert response["error"] == "unhandled exception"
    assert "result" not in response

def test_unknown_action():
    # not described by the spec, so invoked without validation
    response = atl24.lambda_main({"action": "unknown"}, None)
    assert response["error"] == "unhandled exception"
    assert "result" not in response
