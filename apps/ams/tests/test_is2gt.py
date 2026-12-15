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

def test_time_range(query):
    area = {"action": "query", "lon": -105.0, "lat": 39.5, "r": 20, "u": "miles"}
    everything = query("is2gt", area)
    times = sorted(everything["time"])
    t0, t1 = times[len(times) // 4], times[len(times) // 2]
    data = query("is2gt", area | {"t0": t0, "t1": t1})
    assert 0 < data["hits"] < everything["hits"]
    assert data["hits"] == len([t for t in times if t0 <= t <= t1])
    assert all(t0 <= t <= t1 for t in data["time"])
