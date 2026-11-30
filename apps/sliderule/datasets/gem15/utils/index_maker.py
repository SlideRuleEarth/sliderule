#
# Builds the GEM-15 tile index (gem15_tiles.fgb) from the STAC items
# published alongside the GEM-15 Cloud-Optimized GeoTIFFs.
#
#   python index_maker.py [items.ndjson] [output.fgb]
#
# The index is written as FlatGeobuf with its packed R-tree, which the server
# loads several times faster than GeoJSON and reads only the cells near the
# points of a batch request. Writing it requires the GDAL Python bindings.
#
# The default input is the public STAC item list hosted by the data provider:
#   https://storage.googleapis.com/climate-and-sustainability/gem-15/stac/items.ndjson
#
# Each GEM-15 tile covers one 1x1 degree cell, stored in the local UTM zone.
# Neighboring tiles overlap (each tile holds the rectangular UTM grid that
# encloses its cell), so the index stores the 1x1 degree cell itself as the
# footprint: a point is always sampled from the tile that owns its cell.
#
# The index holds one feature per tile with the fields
#   id        cell id, e.g. wm122s45 (west edge -122, south edge 45)
#   group     10x10 degree directory, e.g. p40_m130
#   datetime  nominal acquisition time of the source imagery (NOMINAL_DATETIME);
#             the STAC item datetime is the product creation time and is not used
# The raster file paths are derived from these fields on the server:
#   <asset path>/<group>/<id>/{dsm,dtm}/zall/mosaic.tif
#

import json
import os
import sys
import tempfile
import urllib.request

from osgeo import gdal

DEFAULT_ITEMS = "https://storage.googleapis.com/climate-and-sustainability/gem-15/stac/items.ndjson"
HREF_PREFIX = "https://storage.googleapis.com/climate-and-sustainability/gem-15/"

# GEM-15 publishes no acquisition dates per tile or per pixel. The source imagery
# was acquired through 2024, and most tiles come mainly from 2022-2024 imagery, so
# every tile gets the middle of that period as its sample time.
NOMINAL_DATETIME = "2023-07-01T00:00:00Z"

def cell_edges(cell_id):
    """wm122s45 -> (-122, 45); w15sm35 -> (15, -35)"""
    w, s = cell_id[1:].split("s")
    lon = -int(w[1:]) if w.startswith("m") else int(w)
    lat = -int(s[1:]) if s.startswith("m") else int(s)
    return lon, lat

def read_lines(src):
    if src.startswith("http"):
        with urllib.request.urlopen(src) as rsp:
            for line in rsp:
                yield line.decode("utf-8")
    else:
        with open(src, encoding="utf-8") as f:
            yield from f

def main(src, dst):
    features = []
    for line in read_lines(src):
        if not line.strip():
            continue
        item = json.loads(line)
        props = item["properties"]
        cell = props["gem:cell_id"]
        group = props["gem:group_id"]
        lon, lat = cell_edges(cell)

        # Sanity checks: footprint is the 1x1 degree cell named by the id, and
        # the asset hrefs follow the layout the server derives paths from
        if item["bbox"] != [lon, lat, lon + 1, lat + 1]:
            raise ValueError(f"{cell}: bbox {item['bbox']} does not match cell")
        for kind in ("dsm", "dtm"):
            expected = f"{HREF_PREFIX}{group}/{cell}/{kind}/zall/mosaic.tif"
            if item["assets"][kind]["href"] != expected:
                raise ValueError(f"{cell}: unexpected {kind} href {item['assets'][kind]['href']}")

        ring = [[lon, lat], [lon + 1, lat], [lon + 1, lat + 1], [lon, lat + 1], [lon, lat]]
        features.append({
            "type": "Feature",
            "properties": {"id": cell, "group": group, "datetime": NOMINAL_DATETIME},
            "geometry": {"type": "Polygon", "coordinates": [ring]},
        })

    if len({f["properties"]["id"] for f in features}) != len(features):
        raise ValueError("duplicate cell ids in STAC items")

    features.sort(key=lambda f: f["properties"]["id"])
    with tempfile.TemporaryDirectory() as tmp:
        src_json = os.path.join(tmp, "gem15_tiles.geojson")
        with open(src_json, "w", encoding="utf-8") as f:
            f.write('{"type":"FeatureCollection","name":"gem15_tiles","features":[\n')
            f.write(",\n".join(json.dumps(feat, separators=(",", ":")) for feat in features))
            f.write("\n]}\n")
        gdal.UseExceptions()
        gdal.VectorTranslate(dst, src_json, format="FlatGeobuf", layerName="gem15_tiles",
                             layerCreationOptions=["SPATIAL_INDEX=YES"])
    print(f"wrote {len(features)} tiles to {dst}")

if __name__ == "__main__":
    src = sys.argv[1] if len(sys.argv) > 1 else DEFAULT_ITEMS
    dst = sys.argv[2] if len(sys.argv) > 2 else "gem15_tiles.fgb"
    main(src, dst)
