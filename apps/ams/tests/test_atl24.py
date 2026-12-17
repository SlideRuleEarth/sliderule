def test_atl24_granule(query):
    data = query("atl24", {"action": "granule", "name": "ATL24_20181014001920_02350103_007_01_003_01.h5"})
    assert data["gt1r"]["season"] == 3
    assert data["gt3r"]["bathy_photons"] == 21
    for beam in ["gt1l", "gt1r", "gt2l", "gt2r", "gt3l", "gt3r"]:
        assert beam in data

def test_atl24_time_range(query):
    data = query("atl24", {"action": "query", "t0":"2018-10-14", "t1":"2018-10-15"})
    assert data["hits"] == 848
    assert len(data["granules"]) == 147
    assert "ATL24_20181014001920_02350103_007_01_003_01.h5" in data["granules"]

def test_atl24_season(query):
    data = query("atl24", {"action": "query", "t0":"2019-09-30", "t1":"2019-10-02"})
    assert data["hits"] == 1597
    data = query("atl24", {"action": "query", "t0":"2019-09-30", "t1":"2019-10-02", "season":0})
    assert data["hits"] == 0
    data = query("atl24", {"action": "query", "t0":"2019-09-30", "t1":"2019-10-02", "season":1})
    assert data["hits"] == 674
    data = query("atl24", {"action": "query", "t0":"2019-09-30", "t1":"2019-10-02", "season":2})
    assert data["hits"] == 0
    data = query("atl24", {"action": "query", "t0":"2019-09-30", "t1":"2019-10-02", "season":3})
    assert data["hits"] == 923

def test_atl24_bathy_range(query):
    data = query("atl24", {"action": "query", "t0":"2019-09-30", "t1":"2019-10-02", "photons0":100})
    assert data["hits"] == 1091
    data = query("atl24", {"action": "query", "t0":"2019-09-30", "t1": "2019-10-02", "meandepth1":10})
    assert data["hits"] == 1153
    data = query("atl24", {"action": "query", "t0":"2019-09-30", "t1":"2019-10-02", "mindepth1":10})
    assert data["hits"] == 1283
    data = query("atl24", {"action": "query", "t0":"2019-09-30", "t1":"2019-10-02", "maxdepth0":30})
    assert data["hits"] == 178

def test_atl24_poly(query):
    poly = [
        {"lat": 21.222261686673306, "lon": -73.78074797284968},
        {"lat": 21.07228912392266,  "lon": -73.78074797284968},
        {"lat": 21.07228912392266,  "lon": -73.51303956051089},
        {"lat": 21.222261686673306, "lon": -73.51303956051089},
        {"lat": 21.222261686673306, "lon": -73.78074797284968}
    ]
    data = query("atl24", {"action": "query", "poly":poly})
    assert data["hits"] == 510

def test_atl24_rgt(query):
    data = query("atl24", {"action": "query", "t0":"2018-10-14", "t1":"2018-10-15", "rgt":235})
    assert data["hits"] == 54
    assert len(data["granules"]) == 9
    assert all("_0235" in granule for granule in data["granules"])
    assert "ATL24_20181014001920_02350103_007_01_003_01.h5" in data["granules"]

def test_atl24_granule_filter(query):
    expected = ["ATL24_20181014001920_02350103_007_01_003_01.h5"]
    data = query("atl24", {"action": "query", "granule": {"rgt":235, "cycle":1, "region":3}})
    assert data["hits"] == 6
    assert data["granules"] == expected
    data = query("atl24", {"action": "query", "name_filter": "%$_02350103$_%"})
    assert data["granules"] == expected
