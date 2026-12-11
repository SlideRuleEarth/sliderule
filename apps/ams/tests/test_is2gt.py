def test_find(query):
    data = query("is2gt", {
        "action": "query",
        "lon": -105.0,
        "lat": 39.5,
        "r": 20,
        "u": "miles"
    })
    assert data["hits"] > 0
    assert data["hits"] == len(data["time"]) == len(data["lon"]) == len(data["lat"])

def test_legacy(query):
    data = query("is2gt", {
        "action": "legacy",
        "lon": -105.0, "lat": 39.5, "r": 20, "u": "miles",
    })
    assert data["state"]
    assert len(data["result"]) > 0
