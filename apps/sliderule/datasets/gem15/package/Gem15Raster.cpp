/*
 * Copyright (c) 2021, University of Washington
 * All rights reserved.
 *
 * Redistribution and use in source and binary forms, with or without
 * modification, are permitted provided that the following conditions are met:
 *
 * 1. Redistributions of source code must retain the above copyright notice,
 *    this list of conditions and the following disclaimer.
 *
 * 2. Redistributions in binary form must reproduce the above copyright notice,
 *    this list of conditions and the following disclaimer in the documentation
 *    and/or other materials provided with the distribution.
 *
 * 3. Neither the name of the University of Washington nor the names of its
 *    contributors may be used to endorse or promote products derived from this
 *    software without specific prior written permission.
 *
 * THIS SOFTWARE IS PROVIDED BY THE UNIVERSITY OF WASHINGTON AND CONTRIBUTORS
 * “AS IS” AND ANY EXPRESS OR IMPLIED WARRANTIES, INCLUDING, BUT NOT LIMITED
 * TO, THE IMPLIED WARRANTIES OF MERCHANTABILITY AND FITNESS FOR A PARTICULAR
 * PURPOSE ARE DISCLAIMED. IN NO EVENT SHALL THE UNIVERSITY OF WASHINGTON OR
 * CONTRIBUTORS BE LIABLE FOR ANY DIRECT, INDIRECT, INCIDENTAL, SPECIAL,
 * EXEMPLARY, OR CONSEQUENTIAL DAMAGES (INCLUDING, BUT NOT LIMITED TO,
 * PROCUREMENT OF SUBSTITUTE GOODS OR SERVICES; LOSS OF USE, DATA, OR PROFITS;
 * OR BUSINESS INTERRUPTION) HOWEVER CAUSED AND ON ANY THEORY OF LIABILITY,
 * WHETHER IN CONTRACT, STRICT LIABILITY, OR TORT (INCLUDING NEGLIGENCE OR
 * OTHERWISE) ARISING IN ANY WAY OUT OF THE USE OF THIS SOFTWARE, EVEN IF
 * ADVISED OF THE POSSIBILITY OF SUCH DAMAGE.
 */

/******************************************************************************
 * INCLUDES
 ******************************************************************************/

#include "OsApi.h"
#include "Gem15Raster.h"

#include <string>

/******************************************************************************
 * STATIC DATA
 ******************************************************************************/

const Gem15Raster::layer_info_t Gem15Raster::layers[NUM_LAYERS] = {
    {"dsm", 1, true},   /* DSM:     block-mean surface elevation */
    {"dsm", 2, true},   /* DSM_P5:  5th percentile of sub-cell elevations */
    {"dsm", 3, true},   /* DSM_P50: median of sub-cell elevations */
    {"dsm", 4, true},   /* DSM_P95: 95th percentile of sub-cell elevations */
    {"dsm", 5, false},  /* DSM_STD: standard deviation of sub-cell elevations (a height difference, no datum) */
    {"dtm", 1, true}    /* DTM:     bare-earth terrain elevation */
};

/* EGM96 height bound directly to ITRF2014 (EPSG:7912) through the EGM96 geoid grid */
const char* Gem15Raster::EGM96_ITRF2014_WKT =
    "BOUNDCRS["
        "SOURCECRS[VERTCRS[\"EGM96 height\",VDATUM[\"EGM96 geoid\"],CS[vertical,1],"
            "AXIS[\"gravity-related height (H)\",up,LENGTHUNIT[\"metre\",1]],ID[\"EPSG\",5773]]],"
        "TARGETCRS[GEOGCRS[\"ITRF2014\",DATUM[\"International Terrestrial Reference Frame 2014\","
            "ELLIPSOID[\"GRS 1980\",6378137,298.257222101,LENGTHUNIT[\"metre\",1]]],"
            "PRIMEM[\"Greenwich\",0,ANGLEUNIT[\"degree\",0.0174532925199433]],CS[ellipsoidal,3],"
            "AXIS[\"geodetic latitude (Lat)\",north,ANGLEUNIT[\"degree\",0.0174532925199433]],"
            "AXIS[\"geodetic longitude (Lon)\",east,ANGLEUNIT[\"degree\",0.0174532925199433]],"
            "AXIS[\"ellipsoidal height (h)\",up,LENGTHUNIT[\"metre\",1]],ID[\"EPSG\",7912]]],"
        "ABRIDGEDTRANSFORMATION[\"ITRF2014 to EGM96 height\","
            "METHOD[\"Geographic3D to GravityRelatedHeight (EGM)\",ID[\"EPSG\",9661]],"
            "PARAMETERFILE[\"Geoid (height correction) model file\",\"us_nga_egm96_15.tif\",ID[\"EPSG\",8666]]]]";

/******************************************************************************
 * PROTECTED METHODS
 ******************************************************************************/

/*----------------------------------------------------------------------------
 * Constructor
 *----------------------------------------------------------------------------*/
Gem15Raster::Gem15Raster(lua_State* L, RequestParameters* rqst_parms, const char* key, layer_t _layer):
 GeoIndexedRaster(L, rqst_parms, key, NULL, &overrideTargetCRS),
 layer(layers[_layer]),
 filePath(parms->asset.asset->getPath())
{
    /*
     * Each GEM-15 layer is its own asset with a fixed elevation band (or none
     * for the standard deviation layer). A band selection, or an elevation_bands
     * request that would turn the standard deviation into an elevation band and
     * add the geoid height to it, would bypass the per-layer datum handling.
     */
    if(parms->bands.length() > 0)
    {
        throw RunTimeException(CRITICAL, RTE_FAILURE, "GEM-15 assets do not take a bands parameter; select the layer by asset name");
    }

    if(parms->elevation_bands.length() > 0)
    {
        throw RunTimeException(CRITICAL, RTE_FAILURE, "GEM-15 assets do not take an elevation_bands parameter; the elevation layers are fixed per asset");
    }

    /* Index file: absolute or GDAL virtual path as given, otherwise installed in the configuration directory */
    const char* index = parms->asset.asset->getIndex();
    if(index == NULL || index[0] == '\0')
    {
        throw RunTimeException(CRITICAL, RTE_FAILURE, "GEM-15 asset has no index file");
    }

    if(index[0] == PATH_DELIMETER)
    {
        indexFile = index;
    }
    else
    {
        indexFile = string(CONFDIR) + PATH_DELIMETER_STR + index;
    }
    mlog(DEBUG, "Using GEM-15 index file: %s", indexFile.c_str());
}

/*----------------------------------------------------------------------------
 * Destructor
 *----------------------------------------------------------------------------*/
Gem15Raster::~Gem15Raster(void) = default;

/*----------------------------------------------------------------------------
 * getIndexFile
 *----------------------------------------------------------------------------*/
void Gem15Raster::getIndexFile(const vector<point_info_t>* points, string& file)
{
    static_cast<void>(points);
    file = indexFile;
}

/*----------------------------------------------------------------------------
 * findRasters
 *
 *  Index features are the 1x1 degree cells of the tiles. Neighboring tiles
 *  overlap, so a point is sampled only from the tile that owns its cell.
 *  Tile layout: <path>/<group>/<id>/{dsm,dtm}/zall/mosaic.tif
 *----------------------------------------------------------------------------*/
bool Gem15Raster::findRasters(raster_finder_t* finder)
{
    const vector<OGRFeature*>* flist = finder->featuresList;
    const OGRGeometry* geo = finder->geo;

    try
    {
        for(const OGRFeature* feature : *flist)
        {
            const OGRGeometry* rastergeo = feature->GetGeometryRef();
            if(!rastergeo->Intersects(geo)) continue;

            const char* id = feature->GetFieldAsString("id");
            const char* group = feature->GetFieldAsString("group");
            if(StringLib::size(id) == 0 || StringLib::size(group) == 0)
            {
                mlog(WARNING, "GEM-15 index feature is missing its id or group field");
                continue;
            }

            rasters_group_t* rgroup = new rasters_group_t;
            rgroup->gpsTime = getGmtDate(feature, DATE_TAG, rgroup->gmtDate) / 1000.0;

            raster_info_t rinfo;
            rinfo.elevationBandNum = layer.elevation ? layer.band : GdalRaster::NO_BAND;
            rinfo.tag              = VALUE_TAG;
            rinfo.fileId           = finder->fileDict.add(filePath + "/" + group + "/" + id + "/" + layer.file + "/zall/mosaic.tif");
            rgroup->infovect.push_back(rinfo);

            finder->rasterGroups.push_back(rgroup);
        }
    }
    catch (const RunTimeException &e)
    {
        mlog(e.level(), "Error getting time from raster feature file: %s", e.what());
    }

    return (!finder->rasterGroups.empty());
}

/*----------------------------------------------------------------------------
 * resolveBands
 *----------------------------------------------------------------------------*/
void Gem15Raster::resolveBands(vector<string>& bands)
{
    bands.push_back(std::to_string(layer.band));
}

/*----------------------------------------------------------------------------
 * overrideTargetCRS
 *
 *  Tiles carry only a horizontal CRS (WGS 84 / UTM zone); their heights are
 *  orthometric, referenced to the EGM96 geoid. The target CRS is rebuilt as
 *  ITRF2014 / UTM zone + EGM96 height, with the EGM96 height bound directly
 *  to ITRF2014 through the EGM96 geoid grid. WGS 84 is treated as ITRF2014
 *  (centimeter level), as for the PGC mosaics. Sampled heights are then
 *  returned relative to the ellipsoid of the source CRS (ITRF2014 by default).
 *
 *  The plain compound "WGS 84 / UTM + EPSG:5773" is not used: EGM96 height is
 *  defined only against the WGS 84 datum ensemble, and PROJ then routes an
 *  ITRF2014 point through a regional datum where one exists. Over the United
 *  States, including Alaska, Hawaii and Puerto Rico, and at a tested point in
 *  British Columbia, it picks ITRF2014 -> NAD83(2011) -> WGS 84. At those test
 *  points the route moved the point 0.4 to 1.6 m horizontally and changed the
 *  height by 0.3 to 1.9 m.
 *----------------------------------------------------------------------------*/
OGRErr Gem15Raster::overrideTargetCRS(OGRSpatialReference& target, const void* param)
{
    static_cast<void>(param);

    int north = 0;
    const int zone = target.GetUTMZone(&north);
    if(zone < 1 || zone > 60)
    {
        mlog(ERROR, "Unexpected GEM-15 tile CRS, expected a WGS 84 / UTM zone");
        return OGRERR_FAILURE;
    }

    OGRSpatialReference horizontal;
    OGRSpatialReference vertical;

    OGRErr ogrerr = horizontal.importFromEPSG(ITRF2014_GEOG2D_EPSG);
    if(ogrerr == OGRERR_NONE) ogrerr = horizontal.SetUTM(zone, north);
    if(ogrerr == OGRERR_NONE) ogrerr = vertical.importFromWkt(EGM96_ITRF2014_WKT);
    if(ogrerr == OGRERR_NONE) ogrerr = target.SetCompoundCS("ITRF2014 / UTM + EGM96 height", &horizontal, &vertical);

    if(ogrerr != OGRERR_NONE)
    {
        mlog(ERROR, "Failed to override GEM-15 target CRS for UTM zone %d%s", zone, north ? "N" : "S");
    }

    return ogrerr;
}
