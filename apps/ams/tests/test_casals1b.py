import io
import json
import pytest
import casals1b
from tests.conftest import CASALS1B_SEARCH_MASK

class MockS3:
    """Serves the local copy of the search mask in place of the one in s3"""
    def __init__(self):
        self.keys = []
    def get_object(self, Bucket, Key):
        self.keys.append(Key)
        with open(CASALS1B_SEARCH_MASK, "rb") as f:
            return {"Body": io.BytesIO(f.read())}

@pytest.fixture
def s3(monkeypatch):
    mock = MockS3()
    monkeypatch.setattr(casals1b, "_s3", mock)
    return mock

def test_casals1b_time_range(query):
    data = query("casals1b", {"action": "query", "t0":"2000-01-01", "t1":"2100-01-01"})
    assert data["hits"] > 0
    assert 0 < len(data["granules"]) <= data["hits"]

def test_casals1b_search_mask(query, s3):
    data = query("casals1b", {"action": "search_mask"})
    mask = json.loads(data)
    assert mask["type"] == "FeatureCollection"
    assert s3.keys == [f'{casals1b.PROJECT_FOLDER}/ams/casals1b.geojson']
