def test_atl13_refid(query):
    refid = 5952002394
    data = query("atl13", {"action": "query", "refid": refid})
    assert data["refid"] == refid
    assert 'ATL13_20181014031222_02370101_007_01.h5' in data["granules"]
    assert len(data["granules"]) == 51, len(data["granules"])

def test_atl13_name(query):
    data = query("atl13", {"action": "query", "name": "Caspian Sea"})
    assert 'ATL13_20181014220350_02490101_007_01.h5' in data["granules"], data["granules"]
    assert len(data["granules"]) == 1569, len(data["granules"])

def test_atl13_coord(query):
    data = query("atl13", {"action": "query", "coord": {"lon":-86.79835088109307, "lat":42.762733124439904}})
    assert 'ATL13_20200417014548_03290701_007_01.h5' in data["granules"], data["granules"]
    assert len(data["granules"]) == 594, len(data["granules"])

def test_atl13_time_range(query):
    # a time range on its own filters all granules
    data = query("atl13", {"action": "query", "t0":"2018-10-14", "t1":"2018-10-15"})
    assert data["refid"] is None
    assert data["hits"] == 5
    assert "ATL13_20181014031222_02370101_007_01.h5" in data["granules"]
    assert "ATL13_20181013205512_02330101_007_01.h5" in data["granules"] # named for its rgt start, but its data begins on the 14th
    data = query("atl13", {"action": "query", "t0":"2025-12-01"})
    assert data["hits"] == 184
