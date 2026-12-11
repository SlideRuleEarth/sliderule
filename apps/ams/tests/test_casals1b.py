import json

def test_casals1b_time_range(query):
    data = query("casals1b", {"action": "query", "t0":"2000-01-01", "t1":"2100-01-01"})
    assert data["hits"] > 0
    assert 0 < len(data["granules"]) <= data["hits"]

def test_casals1b_search_mask(query):
    data = query("casals1b", {"action": "search_mask"})
    mask = json.loads(data)
    assert mask["type"] == "FeatureCollection"
