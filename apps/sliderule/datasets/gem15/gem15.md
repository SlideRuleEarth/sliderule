GEM-15 Global Elevation Model (15 meter) Raster Sampling

GEM-15 is a global 15 m surface and terrain elevation model produced by Google from sub-meter optical stereo imagery acquired through 2024. It covers land between 61S and 84N, except for a few excluded countries.

Dataset description and license (CC BY 4.0):
[https://developers.google.com/earth-engine/datasets/catalog/projects_climate-and-sustainability_assets_gem-15_v1](https://developers.google.com/earth-engine/datasets/catalog/projects_climate-and-sustainability_assets_gem-15_v1)

Reference: Batchu, V., Neumann, M., Li, T., Allen, B., Zhang, J., and Van Arsdale, C.: GEM-15: Global surface and terrain elevation models (15 meters) from sub-meter optical stereo imagery, EarthArXiv preprint, https://doi.org/10.31223/X55N75, 2026.

Supported assets (one asset per layer):

| Asset           | Layer                                                        | Vertical reference returned |
|-----------------|--------------------------------------------------------------|-----------------------------|
| `gem15-dsm`     | Digital surface model, block mean of the 0.5 m sub-cells     | ellipsoid (ITRF2014)        |
| `gem15-dsm-p5`  | 5th percentile of the sub-cell surface elevations            | ellipsoid (ITRF2014)        |
| `gem15-dsm-p50` | 50th percentile of the sub-cell surface elevations           | ellipsoid (ITRF2014)        |
| `gem15-dsm-p95` | 95th percentile of the sub-cell surface elevations           | ellipsoid (ITRF2014)        |
| `gem15-dsm-std` | Standard deviation of the sub-cell surface elevations (m)    | none (a height difference)  |
| `gem15-dtm`     | Bare-earth digital terrain model                             | ellipsoid (ITRF2014)        |

The GEM-15 heights are orthometric and referenced to the EGM96 geoid. SlideRule converts the elevation layers to heights above the ellipsoid of the point being sampled (ITRF2014 by default), like the other DEM assets. The conversion uses the EGM96 geoid grid (`us_nga_egm96_15.tif`) bound directly to ITRF2014. The tiles label their horizontal datum as WGS 84 without a realization, and SlideRule treats WGS 84 as equal to ITRF2014, which holds at the centimeter level. This binding keeps PROJ from routing the transformation through a regional datum such as NAD83(2011), which would move a point over the conterminous US by about 1.4 m. The standard deviation layer is returned as stored. Because the standard deviation layer is not an elevation band, it is always sampled with the nearest pixel, and zonal statistics and slope are not computed for it. The assets do not take the `bands` parameter.

Data access:

- The tiles are Cloud-Optimized GeoTIFFs in the public Google Cloud Storage bucket `gs://climate-and-sustainability/gem-15`. SlideRule reads them in place through the bucket's S3-compatible API with unsigned requests.
- Each tile covers one 1x1 degree cell and is stored in the local WGS 84 UTM zone at 15 m spacing. A tile holds the rectangular UTM grid that encloses its cell, so neighboring tiles overlap. SlideRule samples a point only from the tile that owns the point's cell. A point on a cell edge returns one sample from each adjacent tile.
- The sample time is the product creation time of the tile (2026-09-29). GEM-15 does not publish acquisition dates per tile or per pixel.

Tile index:

The tile index `data/gem15_tiles.geojson` lists the 13,485 published tiles. Each feature holds the cell footprint, the cell id, the 10x10 degree group directory, and the STAC item datetime. The index is installed in the server configuration directory. To rebuild the index from the provider's STAC items, run:

```
python utils/index_maker.py https://storage.googleapis.com/climate-and-sustainability/gem-15/stac/items.ndjson data/gem15_tiles.geojson
```
