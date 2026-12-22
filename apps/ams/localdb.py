#
# Run the AMS query functions locally against the latest databases in S3. The manifest is
# discovered locally and never written to DynamoDB. The query functions open the S3 databases
# directly using DuckDB, as they do in Lambda.
#

import os

_manifest = {}

def read_manifest(key):
    if key not in _manifest:
        raise RuntimeError(f"Missing {key}")
    return _manifest[key]

def install(environment_version):
    """Discover the S3 manifest and configure AMS before importing its lambda modules."""
    global _manifest
    os.environ["ENVIRONMENT_VERSION"] = environment_version
    os.environ.setdefault("AWS_DEFAULT_REGION", "us-west-2")
    os.environ.setdefault("PROJECT_BUCKET", "sliderule")
    os.environ.setdefault("PROJECT_FOLDER", "cf")
    os.environ.setdefault("MANIFEST_TABLE", "local-manifest")
    os.environ.setdefault("JOBS_TABLE", "local-jobs")

    import ams
    _manifest = ams.discover_manifest()
    ams.read_manifest = read_manifest
    return ams
