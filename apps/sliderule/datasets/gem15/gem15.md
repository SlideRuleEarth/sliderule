GEM-15 Global Elevation Model (15 meter) Raster Sampling

GEM-15 is a global 15 m surface and terrain elevation model produced by Google from sub-meter optical stereo imagery acquired through 2024. The tiles span 61S to 84N; the Earth Engine catalog page gives the coverage as 60S to 84N. The catalog page states that the dataset excludes Russia, China, Mongolia, Greenland and Antarctica. The catalog page also states that the data over India are offset to comply with Indian geospatial regulations, and that the offsets taper off over tens of kilometers outside India's border.

Dataset description and license (CC BY 4.0):
[https://developers.google.com/earth-engine/datasets/catalog/projects_climate-and-sustainability_assets_gem-15_v1](https://developers.google.com/earth-engine/datasets/catalog/projects_climate-and-sustainability_assets_gem-15_v1)

Reference: Batchu, V., Neumann, M., Li, T., Allen, B., Zhang, J., and Van Arsdale, C.: GEM-15: Global surface and terrain elevation models (15 meters) from sub-meter optical stereo imagery, EarthArXiv preprint, https://doi.org/10.31223/X55N75, 2026.

The native products are a 0.5 m DSM and a 1.0 m DTM. The Earth Engine catalog band descriptions state that each 15 m value is computed from the native model resampled bilinearly to 2.5 m. Table 1 of the preprint also describes the DSM as the mean of 2.5 m sub-cells. The STAC metadata in the bucket instead describes the 15 m values as statistics of the native 0.5 m cells. The preprint (Sect. 3.1.2) also describes the DTM as the median, not the mean, of the 2.5 m sub-cells. The table below follows the catalog.

Supported assets (one asset per layer):

| Asset           | Provider band       | Layer                                                           | Height returned            |
|-----------------|---------------------|-----------------------------------------------------------------|----------------------------|
| `gem15-dsm`     | `dsm`               | Digital surface model, mean of the 2.5 m sub-cells              | vertical frame of points   |
| `gem15-dsm-p5`  | `dsm_percentile_5`  | 5th percentile of the 2.5 m sub-cell surface elevations         | vertical frame of points   |
| `gem15-dsm-p50` | `dsm_percentile_50` | 50th percentile of the 2.5 m sub-cell surface elevations        | vertical frame of points   |
| `gem15-dsm-p95` | `dsm_percentile_95` | 95th percentile of the 2.5 m sub-cell surface elevations        | vertical frame of points   |
| `gem15-dsm-std` | `dsm_std`           | Standard deviation of the 2.5 m sub-cell surface elevations (m) | none (a height difference) |
| `gem15-dtm`     | `dtm`               | Bare-earth digital terrain model, mean of the 2.5 m sub-cells   | vertical frame of points   |

The GEM-15 heights are orthometric and referenced to the EGM96 geoid. The tiles label their horizontal datum as WGS 84. Neither the tiles nor the preprint state the WGS 84 realization, the coordinate epoch, or the geoid grid used. SlideRule converts the elevation layers from EGM96 heights with the EGM96 geoid grid (`us_nga_egm96_15.tif`) bound directly to ITRF2014, and treats WGS 84 as equal to ITRF2014. Recent WGS 84 realizations agree with ITRF2014 and ITRF2020 at the centimeter level. Heights are returned in the horizontal and vertical frame of the points being sampled, like the other DEM assets. For points in ITRF2014 or ITRF2020 the returned heights are ellipsoidal. For points whose frame carries EGM2008 heights, such as the ATL13, ATL24 and bathymetry data frames, the returned heights are EGM2008 heights. For ICESat-2 Release 007 points (ITRF2020), PROJ applies the time-dependent ITRF2020 to ITRF2014 transformation at the epoch of each point. At 45.5N, 121.5W this moves the point by less than 1 mm and changes the height by less than 2 mm. Binding the geoid to ITRF2014 keeps PROJ from routing the transformation through NAD83(2011). Without it, PROJ takes that route for ITRF2014 points over the United States, including Alaska, Hawaii and Puerto Rico. At test points in those regions and in British Columbia, the route moved a point by 0.4 to 1.6 m horizontally and changed its height by 0.3 to 1.9 m.

GEM-15 is not aligned to an altimetry or geodetic reference. The sensor models are refined from the provider's RPCs starting from the ALOS AW3D30 DEM, and the reported accuracies are mostly relative. The catalog page notes regional mean offsets of several meters relative to airborne lidar, and recommends debiasing against local control data where absolute heights matter. Against nine airborne lidar campaigns, the preprint reports mean DSM biases from -4.8 m to +1.9 m (Table E1). For the campaigns in the United States, Brazil, Indonesia and Mozambique, the preprint treats the local vertical datum as EGM2008, so those biases include any offset between the local datum and EGM2008.

The standard deviation layer is returned as stored. Because the standard deviation layer is not an elevation band, it is always sampled with the nearest pixel, and zonal statistics and slope are not computed for it. The assets do not take the `bands` or `elevation_bands` parameters, because each asset fixes its layer and its elevation band.

Data access:

- The tiles are Cloud-Optimized GeoTIFFs in the public Google Cloud Storage bucket `gs://climate-and-sustainability/gem-15`. SlideRule reads them in place through the bucket's S3-compatible API with unsigned requests.
- Each tile covers one 1x1 degree cell and is stored in the local WGS 84 UTM zone at 15 m spacing. A tile holds the rectangular UTM grid that encloses its cell, so neighboring tiles overlap. SlideRule samples a point only from the tile that owns the point's cell. A point on a cell edge returns one sample from each adjacent tile.
- Every tile carries the same nominal sample time, 2023-07-01. GEM-15 does not publish acquisition dates per tile or per pixel. The source imagery was acquired through 2024, and most tiles come mainly from 2022-2024 imagery, so the sample time is the middle of that period and not a measured date. The sample time is not the product creation date of 2026-09-29, and it does not change when the provider rewrites a tile. A `t0`/`t1` time filter that excludes 2023-07-01 drops all GEM-15 samples.

Tile index:

The tile index `data/gem15_tiles.fgb` lists the 13,485 published tiles. Each feature holds the cell footprint, the cell id, the 10x10 degree group directory, and the nominal sample time of 2023-07-01. The index is a FlatGeobuf file with a spatial index, which the server loads faster than GeoJSON and reads only near the points of a batch request. The index is installed in the server configuration directory. To rebuild the index from the provider's STAC items with the GDAL Python bindings installed, run:

```
python utils/index_maker.py https://storage.googleapis.com/climate-and-sustainability/gem-15/stac/items.ndjson data/gem15_tiles.fgb
```
