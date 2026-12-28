# Geolocation Correction

## Overview

SlideRule can correct the three-dimensional position of ICESat-2 photons before processing. The `geoloc_corr` parameter of the `atl03x` endpoint selects the correction. Surface fits, vegetation metrics and raster samples computed in the same request then use the corrected positions. The same parameter corrects the segments of the standard ATL06 and ATL08 products that the `atl06x` and `atl08x` endpoints return.

## Background

The [ICESat-2](/background/ICESat-2.md) page describes the mission, the six laser beams and the ATL03 photon product. Each ATL03 photon has a latitude, a longitude and a height. The position comes from the measured range, the orbital position of the spacecraft and the pointing direction of the Advanced Topographic Laser Altimeter System (ATLAS) instrument and alignment of each laser beam (Neumann et al., 2019). An error in the pointing direction moves the apparent photon position horizontally on the ground. The mission requirement for horizontal geolocation is 6.5 m (1 sigma), and the pre-launch estimate was 4.9 m (Neumann et al., 2019). Independent assessments report horizontal errors of 2.5 to 4.4 m for the six beams in release 003 (mean plus 1 sigma; Luthcke et al., 2021) and 3.5 m ± 1.9 m at corner-cube retroreflectors for release 003 (Magruder et al., 2021). Co-registration to airborne lidar in the McMurdo Dry Valleys gives 4.9 m for release 003 and 4.7 m for release 004 (mean plus 1 sigma; Schenk et al., 2022). The co-registration to airborne lidar described below gives 2.9 to 4.7 m for the six beams (mean plus 1 sigma) for release 007 over the conterminous United States (CONUS). ICESat-2 meets its geolocation requirement in every release assessed. The geolocation changes with each release, so each number applies only to the release assessed.

A horizontal error of a few meters may not matter for relatively flat surfaces like the ice sheets, but it can lead to large vertical errors on sloped terrain. A horizontal error of 4 m changes the apparent height by 0.07 m on a slope of 1 degree and by 1.46 m on a slope of 20 degrees. This slope-dependent error limits comparisons of ICESat-2 heights with other elevation data and ICESat-2 measurements from other dates. The horizontal error of a beam evolves over time. The errors of the same beam on two passes in the same direction are correlated only when the passes are close in time: the correlation is 0.93 one orbit apart and fades over days to weeks. Passes over one site are usually days to months apart, so their errors are largely independent, and the geolocation of an average over many passes is more accurate than the geolocation of a single pass. The average converges to the net offset of 0.27 m described below.

Each orbit is divided into 14 regions, and one data granule is distributed for each region. Regions 02 and 06 cover most of CONUS, spanning latitudes 27 to 59.5 degrees north on ascending and descending passes. The current geolocation correction implementation applies one correction per beam, per granule. Each correction is a three-dimensional translation. This correction removes most of the correlated geolocation error. The error also varies along the track within a granule, but the variation is relatively small, and the current implementation does not attempt to correct this along-track variation (see Planned work).

## Parameters

* `geoloc_corr`: settings of the geolocation correction
    - `correction`: "conus", "manual" or "none" (default)

Most requests need only "conus", which applies the current table of corrections for ICESat-2 over CONUS. The section [The CONUS correction](#geoloc-corr-conus) describes the table.

| `correction` | Source | Coverage | Form |
|---|---|---|---|
| "conus" | table from co-registration to airborne lidar | CONUS, October 2018 to May 2026 | one north, east and up correction per beam, per granule |
| "manual" | values in the request | any granule | one north, east and up correction per beam |
| "none" | no correction | | |

This request returns the corrected photons over an area of interest. The server finds every granule that crosses the polygon in the time range. Each beam of each granule gets its own correction from the table:

```Python
region = [
    {"lat": 39.00, "lon": -108.15},
    {"lat": 39.00, "lon": -108.02},
    {"lat": 39.10, "lon": -108.02},
    {"lat": 39.10, "lon": -108.15},
    {"lat": 39.00, "lon": -108.15}
]
parms = {
    "cnf": 4,
    "t0": "2021-06-01T00:00:00Z",
    "t1": "2021-10-01T00:00:00Z",
    "geoloc_corr": {"correction": "conus"}
}
gdf = sliderule.run("atl03x", parms, aoi=region)
```

The example polygon covers part of Grand Mesa, Colorado. The request returns photons from two granules in the time range. The horizontal correction magnitudes for the eleven beams in the two granules that cross the polygon range from 0.6 m to 3.5 m.

A beam without a correction in the table returns no photons, as [Limits](#geoloc-corr-limits) describes.

The correction is added to the reported position. North and east are in the local tangent plane at each photon, and up is along the local ellipsoid normal. The server applies the correction after photon selection and before ATL06-SR fits, PhoREAL, raster sampling and the geoid correction.

### Manual corrections

With "manual", the server applies corrections that the user supplies, for example from the user's own co-registration. The same values apply to every granule of the request, so a manual correction should be requested one granule at a time.

* `geoloc_corr`
    - `N`: with "manual", a list of six corrections to the north in meters, one per beam in the order gt1l, gt1r, gt2l, gt2r, gt3l, gt3r
    - `E`: with "manual", a list of six corrections to the east in meters, in the same beam order
    - `U`: with "manual", a list of six corrections in the up direction in meters, in the same beam order

This request moves every beam of one granule 1.5 m to the east:

```Python
parms = {
    "cnf": 4,
    "geoloc_corr": {
        "correction": "manual",
        "N": [0.0, 0.0, 0.0, 0.0, 0.0, 0.0],
        "E": [1.5, 1.5, 1.5, 1.5, 1.5, 1.5],
        "U": [0.0, 0.0, 0.0, 0.0, 0.0, 0.0]
    }
}
gdf = sliderule.run("atl03x", parms, aoi=region, resources=["ATL03_20210907081412_11561206_007_01.h5"])
```

## Standard ATL06 and ATL08 segments

The `atl06x` and `atl08x` endpoints accept the same `geoloc_corr` settings. The server applies the correction of a beam to every segment of that beam. The correction for a granule is the correction of the ATL03 granule with the same start time, track, cycle, region and release. [The CONUS correction](#geoloc-corr-conus) describes how the revision is matched.

| Endpoint | Corrected columns | Columns left as they are |
|---|---|---|
| `atl06x` | `latitude`, `longitude`, `h_li` | all other columns, including `x_atc`, `y_atc` and any ancillary field |
| `atl08x` | `latitude`, `longitude`, `h_te_median`; with `use_abs_h`, also `h_canopy`, `h_max_canopy`, `h_min_canopy`, `h_mean_canopy` and `canopy_h_metrics` | all other columns and any ancillary field |

The correction moves the reported position of a segment and adds the up correction to its height. By default the ATL08 canopy heights are relative to the terrain, and the correction does not change them. The correction does not recompute the segment from corrected photons. Recomputing the segment would move it by the same translation to within millimeters, because one translation applies to every photon of a beam. Raster samples requested with `samples` are taken at the corrected positions. The area of interest is tested against the positions in the granule before the correction.

This request returns corrected ATL06 segments for the area and time range of the first example:

```Python
parms = {
    "t0": "2021-06-01T00:00:00Z",
    "t1": "2021-10-01T00:00:00Z",
    "geoloc_corr": {"correction": "conus"}
}
gdf = sliderule.run("atl06x", parms, aoi=region)
```

An ancillary field that holds an absolute height, such as the ATL08 field `terrain/h_te_best_fit`, is returned as stored in the granule. To correct such a field, add the up correction of its beam. With "conus", the up correction of a beam is the difference between `h_te_median` with and without the correction, on any segment with a valid `h_te_median`. The difference is the same for every such segment of the beam to within a fraction of a millimeter.

The ATL13 (`atl13x`) and ATL24 (`atl24x`) endpoints and the legacy endpoints do not apply `geoloc_corr`.

(geoloc-corr-conus)=
## The CONUS correction

With "conus", the server uses a precomputed table of corrections for each beam in each granule over the primary CONUS regions (02 and 06). The table served as of December 2026 is `conus_perbeam_corrections_20261207`. It holds one correction per beam for 57,799 beams in 10,082 ATL03 release 007 granules, from October 2018 to May 2026. The table lists 2,735 more granules that have no correction for any beam. Most are granules with short passes over the Northeast and the Pacific coast, and the rest are mostly in the eastern United States, where limited exposed, stable, sloping ground is available for a solution. The lookup key is the ATL03 file name up to and including the release. The revision is not required to match. When the table does not hold the requested revision, the server uses the latest revision of the same pass that the table holds. The values are preliminary, and the table will be replaced as the methodology and solutions improve.

### Method

The current correction table is derived from co-registration of the ICESat-2 points to a reference airborne lidar digital terrain model. The apparent vertical differences depend on horizontal error, the slope and aspect of the terrain, and the measurement noise of both inputs. Nuth and Kääb (2011) give the relation, and the robust solution for the horizontal error follows from a fit to many height differences on slopes of different aspect (Shean et al., 2026).

* The ICESat-2 heights are ATL06-SR surface fits computed by SlideRule from ATL03 release 007 photons, with 40 m segments posted every 20 m.
* The reference is the 1 m tiled lidar digital terrain model (DTM) from the USGS 3D Elevation Program (3DEP; U.S. Geological Survey, 2024). The reference height of a segment is the mean of all 1 m pixels within a 40 m by 11 m rectangle at the reported segment location. The rectangle is aligned with the ground track. The 11 m width is the observed ICESat-2 footprint diameter (Magruder et al., 2021).
* The fit uses segments on stable ground for the entire granule: shrubland, grassland, bare ground and sparse vegetation in the ESA WorldCover 2021 map (Zanaga et al., 2022). Each segment has an ATL06-SR height uncertainty (`h_sigma`) of 0.5 m or less. Segments on slopes of 3 to 20 degrees constrain the horizontal correction. A beam needs at least 800 of these segments, and the median segment count for valid solutions is about 6,900.
* Each beam of each granule gets its own solution: one horizontal correction and one vertical correction. Slope and aspect are referenced to true north.

### Expected accuracy

All numbers are for one beam of one granule.

* The corrections are large compared with their uncertainty. The horizontal correction is 2.5 ± 1.3 m (mean ± 1 sigma over all beams), which corresponds to a pointing error of about 1 arcsecond. The median horizontal correction is 2.28 m, and 10% of the beams have a horizontal correction of more than 4.25 m.
* The correction of a beam is repeatable to about 0.1 m. Each beam was solved on two independent half samples of its segments, in alternating 20 km blocks along the track. Half the difference of the two horizontal solutions is 0.10 ± 0.08 m (mean ± 1 sigma) over 50,035 beams, with a median of 0.09 m.
* An independent test uses only ICESat-2 crossovers from the full mission and no reference elevation model. Over 11.0 million crossovers of ascending and descending passes on stable ground with slopes of 0.1 to 20 degrees, the spread of the height difference (normalized median absolute deviation) falls from 0.18 m to 0.12 m with the correction.
* The corrections of individual beams point in different directions, but they do not cancel completely. Over all beams for the CONUS granules, the median east correction is 0.15 m and the median north correction is 0.23 m. Together they give a net offset of 0.27 m between ICESat-2 and the 3DEP lidar over CONUS. On average, the correction moves the ICESat-2 photons 0.27 m to the north-northeast. This net offset is much smaller than the 2.28 m median correction of a single beam. The median vertical correction is -0.02 m.

(geoloc-corr-limits)=
### Limits

* A beam without a correction in the table returns no photons, and no ATL06 or ATL08 segments, when "conus" is requested. Granules outside the table's coverage have no correction, and neither do granules of a newer release. The server sends one INFO-level alert per beam, which only verbose logging shows.
* The table holds corrections for granules of regions 02 and 06 only, which span latitudes 27 to 59.5 degrees north. The southern tip of Texas and southern Florida lie south of 27 degrees north, in granules of regions 01 and 07, and they have no corrections.
* The table is keyed by ATL03 granule name. The ATL06 or ATL08 granule of a pass can carry a different revision than the ATL03 granule in the table, and an ATL03 granule can be reprocessed to a new revision. When the table does not hold the requested revision, the server uses the latest revision of the same pass in the table. The revision counts the reprocessing of each product separately, so an ATL06 granule at revision 01 can be made from an ATL03 granule at revision 02.
* If the lookup of the table fails, every beam returns no photons and no segments.
* The correction for each beam is constant along the entire granule.
* The correction is relative to 3DEP lidar, so geolocation errors of the 3DEP data propagate into the corrections. Each beam solution relies on several 3DEP projects that intersect the granule, typically 10 to 18 separate projects, which should mitigate the geolocation bias of any individual 3DEP project.

## Things to know

* The `atl03x`, `atl06x` and `atl08x` endpoints apply the correction. Other endpoints accept the parameter and ignore it.
* The value of `correction` must be lowercase. Any other spelling, for example "CONUS", is ignored without a message, and the request returns uncorrected photons or segments.
* With "manual", each list must hold exactly six values. The server replaces a list of any other length with six zeros and does not report it.
* The request polygon is tested on the uncorrected positions, and `x_atc` and `y_atc` are not corrected.
* Parquet and GeoParquet output and the GeoDataFrame returned by the Python client record the request parameters as the server used them. A misspelled value of `correction` appears there as "none", and a replaced list appears as zeros. The corrections applied by "conus" and the name of the table are not recorded.

## Planned work

The `correction` setting names the correction to apply, and "conus" is the only table available today. New corrections can be added as new values of `correction`. The following are in development, with no release date:

* corrections from ICESat-2 crossovers, which need no reference elevation model and can extend the correction beyond the regions with publicly available, high-accuracy airborne lidar;
* combined lidar co-registration and crossover solutions;
* corrections for other regions with publicly available reference airborne lidar data outside CONUS;
* corrections that vary along the track within a granule;
* corrections for the low-latency ATL03 products.

Recording the applied correction in the output is under discussion.

## References

Luthcke, S. B., Thomas, T. C., Pennington, T. A., Rebold, T. W., Nicholas, J. B., Rowlands, D. D., Gardner, A. S. and Bae, S. (2021). ICESat-2 pointing calibration and geolocation performance. Earth and Space Science, 8(3). https://doi.org/10.1029/2020EA001494

Magruder, L., Brunt, K., Neumann, T., Klotz, B. and Alonzo, M. (2021). Passive ground-based optical techniques for monitoring the on-orbit ICESat-2 altimeter geolocation and footprint diameter. Earth and Space Science, 8(10). https://doi.org/10.1029/2020EA001414

Neumann, T. A., Martino, A. J., Markus, T., et al. (2019). The Ice, Cloud, and Land Elevation Satellite-2 mission: A global geolocated photon product derived from the Advanced Topographic Laser Altimeter System. Remote Sensing of Environment, 233, 111325. https://doi.org/10.1016/j.rse.2019.111325

Nuth, C. and Kääb, A. (2011). Co-registration and bias corrections of satellite elevation data sets for quantifying glacier thickness change. The Cryosphere, 5, 271-290. https://doi.org/10.5194/tc-5-271-2011

Schenk, T., Csatho, B. and Neumann, T. (2022). Assessment of ICESat-2's horizontal accuracy using precisely surveyed terrains in McMurdo Dry Valleys, Antarctica. IEEE Transactions on Geoscience and Remote Sensing, 60, 1-11. https://doi.org/10.1109/TGRS.2022.3147722

Shean, D., Smith, B. and Swinski, J. P. (2026). Terrain- and crossover-based pointing correction for satellite laser altimetry: Toward decimeter-scale 3D geolocation accuracy, anywhere on Earth. AGU Fall Meeting 2026, abstract G32A-06.

U.S. Geological Survey (2024). 1 meter Digital Elevation Models (DEMs) - USGS National Map 3DEP Downloadable Data Collection. U.S. Geological Survey. https://www.sciencebase.gov/catalog/item/543e6b86e4b0fd76af69cf4c

Zanaga, D., Van De Kerchove, R., Daems, D., et al. (2022). ESA WorldCover 10 m 2021 v200. https://doi.org/10.5281/zenodo.7254221
