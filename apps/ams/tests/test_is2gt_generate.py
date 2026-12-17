import io
import os
import shutil
import zipfile
import urllib.error
import duckdb
import pytest
import is2gt
from datetime import datetime, timedelta

# #######################
# Helpers
# #######################

def make_kml(start, vertices):
    """
    A ground track kml of the given number of vertices, once a second from start, with a
    timestamped point every 60 vertices (as in the kml files published by NASA)
    """
    track = [(-29.5 - i * 0.0064, 0.6 + i * 0.064) for i in range(vertices)]
    coordinates = " ".join(f'{lon},{lat},0' for lon, lat in track)
    placemarks = "".join(f"""
        <Folder><Placemark>
            <description>RGT 1
{(start + timedelta(seconds=i)).strftime("%d-%b-%Y %H:%M:%S")}
DOY 73
Cycle 30</description>
            <Point><coordinates>{track[i][0]},{track[i][1]},1 </coordinates></Point>
        </Placemark></Folder>""" for i in range(0, vertices, 60))
    return f"""<?xml version="1.0" encoding="utf-8"?>
<kml xmlns="http://www.opengis.net/kml/2.2"><Document>
    <Placemark><LineString><coordinates>{coordinates}</coordinates></LineString></Placemark>{placemarks}
</Document></kml>"""

def make_cycle_zip(path, starts, vertices=100):
    """
    A cycle zip file with one kml file per start time, laid out the way the published zip
    files can be: nested directories, a __MACOSX directory of resource forks, and other files
    """
    with zipfile.ZipFile(path, "w") as z:
        for i, start in enumerate(starts):
            z.writestr(f'cycle/sub{i % 2}/IS2_RGT_{i:04d}.KML' if i == 0 else f'cycle/sub{i % 2}/IS2_RGT_{i:04d}.kml', make_kml(start, vertices))
            z.writestr(f'__MACOSX/cycle/sub{i % 2}/._IS2_RGT_{i:04d}.kml', b'\x00\x05\x16\x07not kml')
        z.writestr("cycle/readme.txt", "not a kml file")

CYCLE_STARTS = {
    31: [datetime(2026, 3, 14, 8, 0, 0), datetime(2026, 3, 14, 9, 0, 0)],
    32: [datetime(2026, 6, 14, 8, 0, 0), datetime(2026, 6, 14, 9, 0, 0)],
    33: [datetime(2026, 9, 14, 8, 0, 0)],
}

class FakeS3:
    """
    The cycle zip files of the is2gt folder, and a record of the uploads; the zip files of the
    bad cycles hold a malformed kml file among the good ones, and those of the broken cycles
    hold only malformed kml files
    """
    def __init__(self, cycles, extra_keys=(), bad_cycles=(), broken_cycles=()):
        self.keys = {is2gt.cycle_key(cycle): cycle for cycle in cycles}
        self.bad_cycles = set(bad_cycles)
        self.broken_cycles = set(broken_cycles)
        self.extra_keys = list(extra_keys)
        self.downloads = []
        self.uploads = {}
    def get_paginator(self, name):
        fake = self
        class Paginator:
            def paginate(self, Bucket, Prefix, Delimiter):
                keys = list(fake.keys) + [Prefix + key for key in fake.extra_keys]
                return [{"Contents": [{"Key": key} for key in keys[:3]]}, {"Contents": [{"Key": key} for key in keys[3:]]}, {}]
        return Paginator()
    def download_file(self, Bucket, Key, Filename):
        self.downloads.append(Key)
        if Key not in self.keys:
            raise is2gt.botocore.exceptions.ClientError({"Error": {"Code": "404", "Message": "Not Found"}}, "HeadObject")
        if self.keys[Key] in self.broken_cycles:
            with zipfile.ZipFile(Filename, "w") as z:
                z.writestr("cycle/IS2_RGT_0001.kml", "<kml>truncated")
                z.writestr("cycle/IS2_RGT_0002.kml", "<kml>truncated")
            return
        make_cycle_zip(Filename, CYCLE_STARTS[self.keys[Key]])
        if self.keys[Key] in self.bad_cycles:
            with zipfile.ZipFile(Filename, "a") as z:
                z.writestr("cycle/sub1/IS2_RGT_9999.kml", "<kml>truncated")
    def upload_file(self, Filename, Bucket, Key):
        with open(Filename, "rb") as f:
            self.uploads[Key] = f.read()

@pytest.fixture
def project(monkeypatch):
    monkeypatch.setattr(is2gt, "PROJECT_BUCKET", "bucket")
    monkeypatch.setattr(is2gt, "PROJECT_FOLDER", "folder")
    # is2gt takes duckdb from ams, which localdb replaces with a connect that adds a temporary
    # metadata table (shadowing the one the database is generated with)
    monkeypatch.setattr(is2gt, "duckdb", duckdb)

@pytest.fixture
def fetch(monkeypatch):
    """Replaces the fetch from NASA with one of the cycles in published, recording each fetch"""
    fetched = []
    def _fetch(published):
        def fetch_cycle(cycle, zip_file):
            fetched.append(cycle)
            if cycle not in published:
                return False
            make_cycle_zip(zip_file, CYCLE_STARTS[cycle])
            return True
        monkeypatch.setattr(is2gt, "fetch_cycle", fetch_cycle)
        return fetched
    return _fetch

# #######################
# Tests
# #######################

def test_read_ground_track():
    table = is2gt.read_ground_track(make_kml(datetime(2026, 3, 14, 8, 13, 31), 150).encode())
    assert len(table) == 150
    times = table.column("time").to_pylist()
    assert times[0] == datetime(2026, 3, 14, 8, 13, 31)
    assert times[-1] == datetime(2026, 3, 14, 8, 13, 31) + timedelta(seconds=149)

def test_read_ground_track_midnight():
    # the time of a timestamped point at midnight is left out of its description
    kml = make_kml(datetime(2020, 12, 15, 23, 59, 0), 150)
    assert "16-Dec-2020 00:00:00" in kml
    table = is2gt.read_ground_track(kml.replace("16-Dec-2020 00:00:00", "16-Dec-2020").encode())
    assert table.column("time")[60].as_py() == datetime(2020, 12, 16, 0, 0, 0)

def test_read_ground_track_misaligned():
    kml = make_kml(datetime(2026, 3, 14, 8, 0, 0), 150).replace("08:01:00", "08:01:01")
    with pytest.raises(RuntimeError, match="not once a second"):
        is2gt.read_ground_track(kml.encode())

def test_read_cycle(tmp_path):
    zip_file = tmp_path / "cycle31.zip"
    make_cycle_zip(zip_file, CYCLE_STARTS[31])
    tables, unreadable = is2gt.read_cycle(str(zip_file), str(tmp_path))
    # every kml file at any depth (whatever the case of its extension), and nothing else
    assert sorted(table.column("time")[0].as_py() for table in tables) == CYCLE_STARTS[31]
    assert unreadable == {}
    assert not zip_file.exists()
    assert list(tmp_path.iterdir()) == []

def test_read_cycle_unreadable_kml(tmp_path):
    # a kml file that cannot be read is left out, and the rest of the cycle is read
    zip_file = tmp_path / "cycle31.zip"
    make_cycle_zip(zip_file, CYCLE_STARTS[31])
    misaligned = make_kml(datetime(2026, 3, 14, 10, 0, 0), 150).replace("10:01:00", "10:01:01")
    with zipfile.ZipFile(zip_file, "a") as z:
        z.writestr("cycle/sub0/IS2_RGT_8888.kml", misaligned)
        z.writestr("cycle/IS2_RGT_9999.kml", "<kml>truncated")
    tables, unreadable = is2gt.read_cycle(str(zip_file), str(tmp_path))
    assert sorted(table.column("time")[0].as_py() for table in tables) == CYCLE_STARTS[31]
    assert sorted(unreadable) == ["cycle/IS2_RGT_9999.kml", "cycle/sub0/IS2_RGT_8888.kml"]
    assert "not once a second" in unreadable["cycle/sub0/IS2_RGT_8888.kml"]
    assert list(tmp_path.iterdir()) == []

def test_read_cycle_without_readable_kml(tmp_path):
    zip_file = tmp_path / "cycle31.zip"
    with zipfile.ZipFile(zip_file, "w") as z:
        z.writestr("readme.txt", "no kml files")
    with pytest.raises(RuntimeError, match=r"no readable kml files in cycle \(0 unreadable\)"):
        is2gt.read_cycle(str(zip_file), str(tmp_path))
    with zipfile.ZipFile(zip_file, "w") as z:
        z.writestr("IS2_RGT_0001.kml", "<kml>truncated")
    with pytest.raises(RuntimeError, match=r"no readable kml files in cycle \(1 unreadable\)"):
        is2gt.read_cycle(str(zip_file), str(tmp_path))

@pytest.mark.parametrize("cycles", [[1, 2, 3, 4], [0], [-1], [1.0], ["31"], [True], [31, 31], "31", None])
def test_resolve_cycles_invalid(project, tmp_path, cycles):
    with pytest.raises(RuntimeError, match="cycles must"):
        is2gt.resolve_cycles(cycles, FakeS3([]), str(tmp_path))

def test_resolve_cycles_requested(project, tmp_path, fetch):
    fetched = fetch([33])
    s3 = FakeS3([31, 32])
    assert is2gt.resolve_cycles([32, 30, 31], s3, str(tmp_path)) == [32, 30, 31]
    assert fetched == []
    assert s3.uploads == {}

def test_resolve_cycles_next_published(project, tmp_path, fetch):
    fetched = fetch([33])
    s3 = FakeS3([3, 31, 32], extra_keys=["", "is2gt_initial_input.csv", "IS2_RGTs_cycle40_date_time.zip.bak", "IS2_RGTs_cycle032_date_time.zip"])
    assert is2gt.resolve_cycles([], s3, str(tmp_path)) == [32, 33]
    assert fetched == [33]
    assert list(s3.uploads) == ["folder/ams/is2gt/IS2_RGTs_cycle33_date_time.zip"]
    assert (tmp_path / "cycle33.zip").exists()

def test_resolve_cycles_next_unpublished(project, tmp_path, fetch):
    fetched = fetch([])
    s3 = FakeS3([31, 32])
    assert is2gt.resolve_cycles([], s3, str(tmp_path)) == [31, 32]
    assert fetched == [33]
    assert s3.uploads == {}

def test_resolve_cycles_none_in_s3(project, tmp_path, fetch):
    fetch([])
    with pytest.raises(RuntimeError, match="no cycle zip files"):
        is2gt.resolve_cycles([], FakeS3([], extra_keys=["is2gt_initial_input.csv"]), str(tmp_path))

def test_fetch_cycle_unpublished(tmp_path, monkeypatch):
    def urlopen(url, timeout):
        raise urllib.error.HTTPError(url, 404, "Not Found", {}, io.BytesIO(b"<html>not found</html>"))
    monkeypatch.setattr(is2gt.urllib.request, "urlopen", urlopen)
    assert not is2gt.fetch_cycle(33, str(tmp_path / "cycle33.zip"))
    assert list(tmp_path.iterdir()) == []

def test_fetch_cycle_not_zip(tmp_path, monkeypatch):
    monkeypatch.setattr(is2gt.urllib.request, "urlopen", lambda url, timeout: io.BytesIO(b"<html>maintenance</html>"))
    assert not is2gt.fetch_cycle(33, str(tmp_path / "cycle33.zip"))
    assert list(tmp_path.iterdir()) == []

def test_fetch_cycle(tmp_path, monkeypatch):
    make_cycle_zip(tmp_path / "published.zip", CYCLE_STARTS[33])
    urls = []
    def urlopen(url, timeout):
        urls.append(url)
        return open(tmp_path / "published.zip", "rb")
    monkeypatch.setattr(is2gt.urllib.request, "urlopen", urlopen)
    assert is2gt.fetch_cycle(33, str(tmp_path / "cycle33.zip"))
    assert urls == ["https://icesat-2.gsfc.nasa.gov/sites/default/files/page_files/IS2_RGTs_cycle33_date_time.zip"]
    assert zipfile.is_zipfile(tmp_path / "cycle33.zip")

def test_generate(project, tmp_path, fetch, monkeypatch):
    fetch([33])
    s3 = FakeS3([31, 32])
    monkeypatch.setattr(is2gt.boto3, "client", lambda name: s3)
    result = is2gt.generate_gateway_api({})
    assert result["source"] == "s3://bucket/folder/ams/is2gt/IS2_RGTs_cycle32_date_time.zip,s3://bucket/folder/ams/is2gt/IS2_RGTs_cycle33_date_time.zip"
    assert result["skipped"] == []
    # the fetched cycle is uploaded and read from where it was fetched, the latest cycle is downloaded
    assert s3.downloads == ["folder/ams/is2gt/IS2_RGTs_cycle32_date_time.zip"]
    db_key = result["db"].removeprefix("s3://bucket/")
    assert sorted(s3.uploads) == [db_key, "folder/ams/is2gt/IS2_RGTs_cycle33_date_time.zip"]
    # the database has every second of every kml file of both cycles, in time order
    db_file = tmp_path / "is2gt.db"
    db_file.write_bytes(s3.uploads[db_key])
    db = duckdb.connect(str(db_file), read_only=True)
    db.execute("LOAD spatial;")
    times = [row[0] for row in db.execute("SELECT time FROM is2gtdb").fetchall()]
    expected = sorted(start + timedelta(seconds=i) for start in CYCLE_STARTS[32] + CYCLE_STARTS[33] for i in range(100))
    assert times == expected
    assert db.execute("SELECT ST_X(geometry), ST_Y(geometry) FROM is2gtdb LIMIT 1").fetchall() == [(-29.5, 0.6)]
    metadata = dict(db.execute("SELECT key, value FROM metadata").fetchall())
    assert metadata["cycles"] == "32,33"
    assert metadata["skipped"] == "0"
    assert metadata["source"] == result["source"]
    db.close()
    assert not os.path.exists("/tmp/is2gt.db")

def read_db(s3, result, tmp_path):
    db_file = tmp_path / "is2gt.db"
    db_file.write_bytes(s3.uploads[result["db"].removeprefix("s3://bucket/")])
    db = duckdb.connect(str(db_file), read_only=True)
    times = [row[0] for row in db.execute("SELECT time FROM is2gtdb").fetchall()]
    metadata = dict(db.execute("SELECT key, value FROM metadata").fetchall())
    db.close()
    return times, metadata

def test_generate_missing_cycle(project, tmp_path, fetch, monkeypatch):
    # a requested cycle that is not in s3 is skipped whole, and the rest are used
    fetch([])
    s3 = FakeS3([31, 32])
    monkeypatch.setattr(is2gt.boto3, "client", lambda name: s3)
    result = is2gt.generate_gateway_api({"cycles": [30, 31]})
    assert [(entry["cycle"], "file" in entry) for entry in result["skipped"]] == [(30, False)]
    assert "unable to download cycle 30" in result["skipped"][0]["error"]
    assert result["source"] == "s3://bucket/folder/ams/is2gt/IS2_RGTs_cycle31_date_time.zip"
    times, metadata = read_db(s3, result, tmp_path)
    assert len(times) == 200
    assert metadata["cycles"] == "31"
    assert metadata["skipped"] == "1"

def test_generate_unreadable_kml(project, tmp_path, fetch, monkeypatch):
    # a malformed kml file is skipped, and the rest of its cycle is used
    fetch([])
    s3 = FakeS3([31, 32, 33], bad_cycles=[32])
    monkeypatch.setattr(is2gt.boto3, "client", lambda name: s3)
    result = is2gt.generate_gateway_api({"cycles": [31, 32, 33]})
    assert len(result["skipped"]) == 1
    assert result["skipped"][0]["cycle"] == 32
    assert result["skipped"][0]["file"] == "cycle/sub1/IS2_RGT_9999.kml"
    times, metadata = read_db(s3, result, tmp_path)
    assert times == sorted(start + timedelta(seconds=i) for start in CYCLE_STARTS[31] + CYCLE_STARTS[32] + CYCLE_STARTS[33] for i in range(100))
    assert metadata["cycles"] == "31,32,33"
    assert metadata["skipped"] == "1"
    assert not os.path.exists("/tmp/is2gt.db")

def test_generate_unreadable_cycle(project, tmp_path, fetch, monkeypatch):
    # a cycle with no kml file that can be read is skipped whole, after its unreadable files
    fetch([])
    s3 = FakeS3([31, 32], broken_cycles=[32])
    monkeypatch.setattr(is2gt.boto3, "client", lambda name: s3)
    result = is2gt.generate_gateway_api({"cycles": [31, 32]})
    assert result["skipped"] == [{"cycle": 32, "error": "no readable kml files in cycle (2 unreadable)"}]
    times, metadata = read_db(s3, result, tmp_path)
    assert len(times) == 200
    assert metadata["cycles"] == "31"

def test_generate_fetched_cycle_unreadable(project, tmp_path, fetch, monkeypatch):
    # the cycle fetched from NASA is uploaded before it is read, and skipped if it cannot be read
    fetch([33])
    s3 = FakeS3([31, 32])
    monkeypatch.setattr(is2gt.boto3, "client", lambda name: s3)
    def read_cycle(zip_file, work_dir, read_cycle=is2gt.read_cycle):
        if zip_file.endswith("cycle33.zip"):
            raise RuntimeError("bad kml")
        return read_cycle(zip_file, work_dir)
    monkeypatch.setattr(is2gt, "read_cycle", read_cycle)
    result = is2gt.generate_gateway_api({})
    assert result["skipped"] == [{"cycle": 33, "error": "bad kml"}]
    assert "folder/ams/is2gt/IS2_RGTs_cycle33_date_time.zip" in s3.uploads
    _, metadata = read_db(s3, result, tmp_path)
    assert metadata["cycles"] == "32"

def test_generate_no_readable_cycle(project, fetch, monkeypatch):
    fetch([])
    s3 = FakeS3([31, 32], broken_cycles=[31])
    monkeypatch.setattr(is2gt.boto3, "client", lambda name: s3)
    with pytest.raises(RuntimeError, match=r"none of cycles \[30, 31\] could be read"):
        is2gt.generate_gateway_api({"cycles": [30, 31]})
    assert s3.uploads == {}
    assert not os.path.exists("/tmp/is2gt.db")
