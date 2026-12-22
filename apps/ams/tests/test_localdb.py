import io
import importlib
from types import SimpleNamespace

import boto3
import duckdb
import pytest

import localdb


class FakeS3:
    def get_paginator(self, operation):
        assert operation == "list_objects_v2"
        return self

    def paginate(self, Bucket, Prefix, Delimiter):
        assert (Bucket, Prefix, Delimiter) == ("test-bucket", "test-folder/ams/", "/")
        return [
            {"Contents": [{"Key": Prefix + "atl03r7-2025-01-01-00-00-00.db"}]},
            {"Contents": [
                {"Key": Prefix + "atl03r7-2026-01-01-00-00-00.db"},
                {"Key": Prefix + "atl03r7-2027-01-01-00-00-00.db.bak"},
                {"Key": Prefix + "casals1b-2026-01-01-00-00-00.db"},
            ]},
        ]

    def get_object(self, Bucket, Key):
        assert (Bucket, Key) == ("test-bucket", "test-folder/ams/casals1b.geojson")
        return {"Body": io.BytesIO(b'{"type": "FeatureCollection", "features": []}')}


class FakeDuckDB:
    def __init__(self):
        self.connections = []
        self.fail_connect = False

    def connect(self, database, read_only=False):
        self.connections.append((database, read_only))
        if self.fail_connect:
            raise OSError("connection failed")
        db = duckdb.connect()
        db.execute("CREATE TABLE metadata AS SELECT 'source' AS key, 'S3 database' AS value")
        db.execute("CREATE TABLE data AS SELECT 42 AS value")
        return db


@pytest.fixture
def configured(monkeypatch):
    s3 = FakeS3()
    remote = FakeDuckDB()
    monkeypatch.setenv("PROJECT_BUCKET", "test-bucket")
    monkeypatch.setenv("PROJECT_FOLDER", "test-folder")
    monkeypatch.setenv("MANIFEST_TABLE", "local-manifest")
    monkeypatch.setenv("AWS_DEFAULT_REGION", "us-west-2")
    monkeypatch.setattr(boto3, "client", lambda service: s3)
    monkeypatch.setattr(boto3, "resource", lambda service: SimpleNamespace(Table=lambda name: object()))
    ams = importlib.import_module("ams")
    monkeypatch.setattr(ams, "PROJECT_BUCKET", "test-bucket")
    monkeypatch.setattr(ams, "PROJECT_FOLDER", "test-folder")
    monkeypatch.setattr(ams, "_manifest", object())
    monkeypatch.setattr(ams, "read_manifest", ams.read_manifest)
    monkeypatch.setattr(ams, "duckdb", ams.duckdb)
    monkeypatch.setattr(ams, "_database", None)
    monkeypatch.setattr(ams, "_filename", None)
    monkeypatch.setattr(ams, "_metadata", None)
    monkeypatch.setattr(localdb, "_manifest", {})
    localdb.install("test")
    assert ams.duckdb is duckdb
    monkeypatch.setattr(ams, "duckdb", remote)
    yield ams, remote
    if ams._database:
        ams._database.close()


def test_local_manifest_and_database(configured):
    ams, remote = configured
    url = "s3://test-bucket/test-folder/ams/atl03r7-2026-01-01-00-00-00.db"
    assert ams.read_manifest("atl03r7") == url
    with pytest.raises(RuntimeError, match="Missing atl24r3"):
        ams.read_manifest("atl24r3")
    db, metadata = ams.open_database("atl03r7")
    assert db.execute("SELECT value FROM data").fetchone() == (42,)
    assert metadata == {"source": "S3 database"}
    assert remote.connections == [(url, True)]
    assert ams.open_database("atl03r7")[0] is db
    assert remote.connections == [(url, True)]
    db.close()
    ams._database = None
    ams.open_database("atl03r7")
    assert remote.connections == [(url, True), (url, True)]


def test_connection_failure_can_be_retried(configured):
    ams, remote = configured
    remote.fail_connect = True
    with pytest.raises(OSError, match="connection failed"):
        ams.open_database("atl03r7")
    remote.fail_connect = False
    db, _ = ams.open_database("atl03r7")
    assert db.execute("SELECT value FROM data").fetchone() == (42,)
    assert len(remote.connections) == 2


def test_gateway_publishes_discovered_manifest(configured, monkeypatch):
    ams, _ = configured
    items = []
    monkeypatch.setattr(ams, "_manifest", SimpleNamespace(put_item=lambda Item: items.append(Item)))
    manifest = ams.build_manifest_gateway_api({})
    assert items == [{"id": key, "value": value} for key, value in manifest.items()]
    assert manifest["atl03r7"].endswith("atl03r7-2026-01-01-00-00-00.db")


def test_search_mask_uses_s3(configured, monkeypatch):
    _, remote = configured
    casals1b = importlib.import_module("casals1b")
    monkeypatch.setattr(casals1b, "_s3", None)
    monkeypatch.setattr(casals1b, "PROJECT_BUCKET", "test-bucket")
    monkeypatch.setattr(casals1b, "PROJECT_FOLDER", "test-folder")
    response = casals1b.lambda_main({"action": "search_mask"}, None)
    assert response["result"] == '{"type": "FeatureCollection", "features": []}'
    assert remote.connections == [("s3://test-bucket/test-folder/ams/casals1b-2026-01-01-00-00-00.db", True)]
