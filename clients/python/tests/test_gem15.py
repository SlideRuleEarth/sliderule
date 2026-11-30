"""Tests for sliderule GEM-15 raster support."""

import pytest
from pathlib import Path
import sliderule
from sliderule import raster

TESTDIR = Path(__file__).parent

# Expected values are ellipsoidal heights (ITRF2014): the raw EGM96 pixel value
# read from the source tile plus the EGM96 geoid height at the point.
tolerance = 1.0e-3

lon = -121.5
lat = 45.5

tile = "/vsis3/climate-and-sustainability/gem-15/p40_m130/wm122s45"
fileTime = 1372204818

expected = {
    "gem15-dsm":     (1210.9531536102, tile + "/dsm/zall/mosaic.tif"),
    "gem15-dsm-p5":  (1203.0937786102, tile + "/dsm/zall/mosaic.tif"),
    "gem15-dsm-p50": (1212.0466594696, tile + "/dsm/zall/mosaic.tif"),
    "gem15-dsm-p95": (1215.2604045868, tile + "/dsm/zall/mosaic.tif"),
    "gem15-dsm-std": (3.4294636250,    tile + "/dsm/zall/mosaic.tif"),
    "gem15-dtm":     (1196.1751995087, tile + "/dtm/zall/mosaic.tif"),
}


class TestGem15:
    @pytest.mark.parametrize("asset", list(expected.keys()))
    def test_samples(self, init, asset):
        rqst = {"samples": {"asset": asset}, "coordinates": [[lon, lat]]}
        rsps = sliderule.source("samples", rqst)
        assert init
        sample = rsps["samples"][0][0]
        value, file = expected[asset]
        assert abs(sample["value"] - value) < tolerance
        assert sample["file"] == file
        assert sample["time"] == fileTime

    def test_sample_api(self, init):
        gdf = raster.sample("gem15-dtm", [[lon, lat], [lon + 0.001, lat + 0.001]])
        assert init
        assert len(gdf) == 2
        assert abs(gdf["value"].iat[0] - expected["gem15-dtm"][0]) < tolerance
