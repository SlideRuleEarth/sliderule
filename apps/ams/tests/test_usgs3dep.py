def test_3dep_id(query):
    data = query("usgs3dep", {"action": "tile", "id": "USGS_1M_10_x56y524_WA_KingCounty_2021_B21"})
    assert data["id"] == 'USGS_1M_10_x56y524_WA_KingCounty_2021_B21'
    assert data["assets"]["elevation"]["href"] == 'https://prd-tnm.s3.amazonaws.com/StagedProducts/Elevation/1m/Projects/WA_KingCounty_2021_B21/TIFF/USGS_1M_10_x56y524_WA_KingCounty_2021_B21.tif'
    assert data["assets"]["elevation"]["raster:bands"][0]["data_type"] == 'float32'

def test_3dep_time_range(query):
    data = query("usgs3dep", {"action": "query", "t0":"2018-10-14", "t1":"2018-10-15"})
    assert data["hits"] == 23
    ids = [feature["id"] for feature in data["features"]]
    assert "USGS_one_meter_x46y441_UT_Sanpete_2018" in ids, f'{ids}'

def test_dep_poly(query):
    poly = [
        {"lon": -107.88014597969254, "lat": 38.86682337659025},
        {"lon": -107.88014597969254, "lat": 39.106829776489064},
        {"lon": -108.22632700395818, "lat": 39.106829776489064},
        {"lon": -108.22632700395818, "lat": 38.86682337659025},
        {"lon": -107.88014597969254, "lat": 38.86682337659025}
    ]
    data = query("usgs3dep", {"action": "query", "poly":poly})
    assert data["hits"] == 27
    ids = [feature["id"] for feature in data["features"]]
    assert "USGS_one_meter_x23y432_CO_MesaCo_QL2_UTM12_2016" in ids, f'{ids}'

def test_3dep_id_sql_injection(invoke):
    # the id is a query parameter, so a quote in it cannot widen the query to every row
    response = invoke("usgs3dep", {"action": "tile", "id": "XXXXX' OR TRUE OR id == '"})
    assert "error" in response
    assert "result" not in response
