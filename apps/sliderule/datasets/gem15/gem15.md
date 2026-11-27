GEM-15 Global Elevation Model (15 meter) Raster Sampling

GEM-15 is a global 15 m surface and terrain elevation model produced by Google from sub-meter optical stereo imagery acquired through 2024. The tiles span 61S to 84N; the Earth Engine catalog page gives the coverage as 60S to 84N. The catalog page states that the dataset excludes Russia, China, Mongolia, Greenland and Antarctica. The catalog page also states that the data over India are offset to comply with Indian geospatial regulations, and that the offsets taper off over tens of kilometers outside India's border.

Dataset description and license (CC BY 4.0):
[https://developers.google.com/earth-engine/datasets/catalog/projects_climate-and-sustainability_assets_gem-15_v1](https://developers.google.com/earth-engine/datasets/catalog/projects_climate-and-sustainability_assets_gem-15_v1)

Reference: Batchu, V., Neumann, M., Li, T., Allen, B., Zhang, J., and Van Arsdale, C.: GEM-15: Global surface and terrain elevation models (15 meters) from sub-meter optical stereo imagery, EarthArXiv preprint, https://doi.org/10.31223/X55N75, 2026.

The native products are a 0.5 m DSM and a 1.0 m DTM. The Earth Engine catalog band descriptions state that each 15 m value is computed from the native model resampled bilinearly to 2.5 m. Table 1 of the preprint also describes the DSM as the mean of 2.5 m sub-cells. The STAC metadata in the bucket instead describes the 15 m values as statistics of the native 0.5 m cells. The table below follows the catalog.

Supported assets (one asset per layer):

| Asset           | Layer                                                            | Vertical reference returned |
|-----------------|------------------------------------------------------------------|-----------------------------|
| `gem15-dsm`     | Digital surface model, mean of the 2.5 m sub-cells               | ellipsoid (ITRF2014)        |
| `gem15-dsm-p5`  | 5th percentile of the 2.5 m sub-cell surface elevations          | ellipsoid (ITRF2014)        |
| `gem15-dsm-p50` | 50th percentile of the 2.5 m sub-cell surface elevations         | ellipsoid (ITRF2014)        |
| `gem15-dsm-p95` | 95th percentile of the 2.5 m sub-cell surface elevations         | ellipsoid (ITRF2014)        |
| `gem15-dsm-std` | Standard deviation of the 2.5 m sub-cell surface elevations (m)  | none (a height difference)  |
| `gem15-dtm`     | Bare-earth digital terrain model, mean of the 2.5 m sub-cells    | ellipsoid (ITRF2014)        |

The GEM-15 heights are orthometric and referenced to the EGM96 geoid. SlideRule converts the elevation layers to heights above the ellipsoid of the point being sampled (ITRF2014 by default), like the other DEM assets. The conversion uses the EGM96 geoid grid (`us_nga_egm96_15.tif`) bound directly to ITRF2014. The tiles label their horizontal datum as WGS 84 without a realization, and SlideRule treats WGS 84 as equal to ITRF2014, which holds at the centimeter level. This binding keeps PROJ from routing the transformation through NAD83(2011). Without it, PROJ takes that route over the United States, including Alaska, Hawaii and Puerto Rico. At test points in those regions and in British Columbia, the route moved a point by 0.4 to 1.6 m horizontally and changed its height by 0.3 to 1.9 m.

The standard deviation layer is returned as stored. Because the standard deviation layer is not an elevation band, it is always sampled with the nearest pixel, and zonal statistics and slope are not computed for it. The assets do not take the `bands` or `elevation_bands` parameters, because each asset fixes its layer and its elevation band.

Data access:

- The tiles are Cloud-Optimized GeoTIFFs in the public Google Cloud Storage bucket `gs://climate-and-sustainability/gem-15`. SlideRule reads them in place through the bucket's S3-compatible API with unsigned requests.
- Each tile covers one 1x1 degree cell and is stored in the local WGS 84 UTM zone at 15 m spacing. A tile holds the rectangular UTM grid that encloses its cell, so neighboring tiles overlap. SlideRule samples a point only from the tile that owns the point's cell. A point on a cell edge returns one sample from each adjacent tile.
- Every tile carries the same sample time, the product creation date of 2026-09-29, taken from the STAC item datetime. GEM-15 does not publish acquisition dates per tile or per pixel. The sample time does not change when the provider rewrites a tile later. A `t0`/`t1` time filter that excludes 2026-09-29 drops all GEM-15 samples.

Tile index:

The tile index `data/gem15_tiles.geojson` lists the 13,485 published tiles. Each feature holds the cell footprint, the cell id, the 10x10 degree group directory, and the STAC item datetime. The index is installed in the server configuration directory. To rebuild the index from the provider's STAC items, run:

```
python utils/index_maker.py https://storage.googleapis.com/climate-and-sustainability/gem-15/stac/items.ndjson data/gem15_tiles.geojson
```
