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
 * INCLUDE
 ******************************************************************************/

#include "OsApi.h"
#include "RequestParameters.h"
#include "OutputLib.h"
#include "SystemConfig.h"

/******************************************************************************
 * STATIC DATA
 ******************************************************************************/

const char* RequestParameters::OBJECT_TYPE = "RequestParameters";
const char* RequestParameters::LUA_META_NAME = "RequestParameters";
const struct luaL_Reg RequestParameters::LUA_META_TABLE[] = {
    {"export",      luaExport},
    {"encode",      luaEncode},
    {"describe",    luaDescribe},
    {"polygon",     luaProjectedPolygonIncludes},
    {"mask",        luaRegionMaskIncludes},
    {"__index",     luaGetField},
    {"__newindex",  luaSetField},
    {"length",      luaGetLength},
    {"hasoutput",   luaHasOutput},
    {"witharrow",   luaHasArrowOutput},
    {"withlas",     luaHasLasOutput},
    {"samplers",    luaGetSamplers},
    {"withsamplers",luaWithSamplers},
    {"setcatalog",  luaSetCatalog},
    {NULL,          NULL}
};

/******************************************************************************
 * CLASS METHODS
 ******************************************************************************/

/*----------------------------------------------------------------------------
 * luaExport - export() --> lua table
 *----------------------------------------------------------------------------*/
int RequestParameters::luaExport (lua_State* L)
{
    int num_rets = 1;

    try
    {
        const RequestParameters* lua_obj = dynamic_cast<RequestParameters*>(getLuaSelf(L, 1));
        const char* sampler = getLuaString(L, 2, true, NULL);

        if(!sampler)
        {
            num_rets = lua_obj->toLua(L);
        }
        else
        {
            lua_obj->samplers[sampler].toLua(L);
        }
    }
    catch(const RunTimeException& e)
    {
        mlog(e.level(), "Error exporting %s: %s", OBJECT_TYPE, e.what());
        lua_pushnil(L);
    }

    return num_rets;
}

/*----------------------------------------------------------------------------
 * luaEncode - encode() --> json
 *----------------------------------------------------------------------------*/
int RequestParameters::luaEncode (lua_State* L)
{
    try
    {
        const RequestParameters* lua_obj = dynamic_cast<RequestParameters*>(getLuaSelf(L, 1));
        const char* sampler = getLuaString(L, 2, true, NULL);

        if(!sampler)
        {
            const string& json_str = lua_obj->toJson();
            lua_pushstring(L, json_str.c_str());
        }
        else
        {
            const string& json_str = lua_obj->samplers[sampler].toJson();
            lua_pushstring(L, json_str.c_str());
        }
    }
    catch(const RunTimeException& e)
    {
        mlog(e.level(), "Error encoding %s: %s", OBJECT_TYPE, e.what());
        lua_pushnil(L);
    }

    return 1;
}

/*----------------------------------------------------------------------------
 * luaDescribe - decsribe() --> openapi
 *----------------------------------------------------------------------------*/
int RequestParameters::luaDescribe (lua_State* L)
{
    try
    {
        const RequestParameters* lua_obj = dynamic_cast<RequestParameters*>(getLuaSelf(L, 1));
        const char* description = getLuaString(L, 2);
        lua_pushstring(L, lua_obj->toOpenApi(description).c_str());
    }
    catch(const RunTimeException& e)
    {
        mlog(e.level(), "Error describing %s: %s", OBJECT_TYPE, e.what());
        lua_pushnil(L);
    }

    return 1;
}

/*----------------------------------------------------------------------------
 * luaProjectedPolygonIncludes - poly(lon, lat)
 *----------------------------------------------------------------------------*/
int RequestParameters::luaProjectedPolygonIncludes (lua_State* L)
{
    try
    {
        const RequestParameters* lua_obj = dynamic_cast<RequestParameters*>(getLuaSelf(L, 1));
        const double lon = getLuaFloat(L, 2);
        const double lat = getLuaFloat(L, 3);
        const bool includes = lua_obj->polyIncludes(lon, lat);
        lua_pushboolean(L, includes);
    }
    catch(const RunTimeException& e)
    {
        mlog(e.level(), "Error testing for inclusion in polygon: %s", e.what());
        lua_pushnil(L);
    }

    return 1;
}

/*----------------------------------------------------------------------------
 * luaRegionMaskIncludes - mask(lon, lat)
 *----------------------------------------------------------------------------*/
int RequestParameters::luaRegionMaskIncludes (lua_State* L)
{
    try
    {
        const RequestParameters* lua_obj = dynamic_cast<RequestParameters*>(getLuaSelf(L, 1));
        const double lon = getLuaFloat(L, 2);
        const double lat = getLuaFloat(L, 3);
        const bool includes = lua_obj->maskIncludes(lon, lat);
        lua_pushboolean(L, includes);
    }
    catch(const RunTimeException& e)
    {
        mlog(e.level(), "Error testing for inclusion in region mask: %s", e.what());
        lua_pushnil(L);
    }

    return 1;
}

/*----------------------------------------------------------------------------
 * luaGetField - [<field_name>]
 *----------------------------------------------------------------------------*/
int RequestParameters::luaGetField (lua_State* L)
{
    try
    {
        const RequestParameters* lua_obj = dynamic_cast<RequestParameters*>(getLuaSelf(L, 1));
        const char* field_name = getLuaString(L, 2);

        // check the metatable for the key (to support functions)
        luaL_getmetatable(L, lua_obj->LuaMetaName);
        lua_pushstring(L, field_name);
        lua_rawget(L, -2);
        if (!lua_isnil(L, -1))  return 1;
        else lua_pop(L, 1);

        // handle field access
        return lua_obj->fields[field_name].field->toLua(L);
    }
    catch(const RunTimeException& e)
    {
        mlog(DEBUG, "unable to retrieve field: %s", e.what());
        lua_pushnil(L);
    }

    return 1;
}

/*----------------------------------------------------------------------------
 * luaSetField - [<field_name>]
 *----------------------------------------------------------------------------*/
int RequestParameters::luaSetField (lua_State* L)
{
    try
    {
        const RequestParameters* lua_obj = dynamic_cast<RequestParameters*>(getLuaSelf(L, 1));
        const char* field_name = getLuaString(L, 2);
        lua_obj->fields[field_name].field->fromLua(L, 3);
    }
    catch(const RunTimeException& e)
    {
        mlog(e.level(), "error retrieving field: %s", e.what());
    }

    return 0;
}

/*----------------------------------------------------------------------------
 * luaGetLength
 *----------------------------------------------------------------------------*/
int RequestParameters::luaGetLength (lua_State* L)
{
    try
    {
        RequestParameters* lua_obj = dynamic_cast<RequestParameters*>(getLuaSelf(L, 1));
        const char* field_name = getLuaString(L, 2);
        const long len = (*lua_obj)[field_name].length();
        lua_pushinteger(L, len);
    }
    catch(const RunTimeException& e)
    {
        mlog(e.level(), "error retrieving length: %s", e.what());
        lua_pushinteger(L, 0);
    }

    return 1;
}

/*----------------------------------------------------------------------------
 * luaHasOutput
 *----------------------------------------------------------------------------*/
int RequestParameters::luaHasOutput (lua_State* L)
{
    try
    {
        RequestParameters* lua_obj = dynamic_cast<RequestParameters*>(getLuaSelf(L, 1));
        lua_pushboolean(L, !lua_obj->output.path.value.empty());
    }
    catch(const RunTimeException& e)
    {
        mlog(e.level(), "error retrieving field: %s", e.what());
        lua_pushboolean(L, false);
    }

    return 1;
}

/*----------------------------------------------------------------------------
 * luaHasArrowOutput
 *----------------------------------------------------------------------------*/
int RequestParameters::luaHasArrowOutput (lua_State* L)
{
    try
    {
        RequestParameters* lua_obj = dynamic_cast<RequestParameters*>(getLuaSelf(L, 1));
        lua_pushboolean(L, OutputLib::isArrow(lua_obj->output.format.value));
    }
    catch(const RunTimeException& e)
    {
        mlog(e.level(), "error retrieving field: %s", e.what());
        lua_pushboolean(L, false);
    }

    return 1;
}

/*----------------------------------------------------------------------------
 * luaHasLasOutput
 *----------------------------------------------------------------------------*/
int RequestParameters::luaHasLasOutput (lua_State* L)
{
    try
    {
        RequestParameters* lua_obj = dynamic_cast<RequestParameters*>(getLuaSelf(L, 1));
        lua_pushboolean(L, OutputLib::isLas(lua_obj->output.format.value));
    }
    catch(const RunTimeException& e)
    {
        mlog(e.level(), "error retrieving field: %s", e.what());
        lua_pushboolean(L, false);
    }

    return 1;
}

/*----------------------------------------------------------------------------
 * luaGetSamplers
 *----------------------------------------------------------------------------*/
int RequestParameters::luaGetSamplers (lua_State* L)
{
    try
    {
        RequestParameters* lua_obj = dynamic_cast<RequestParameters*>(getLuaSelf(L, 1));

        // create table of GeoFields
        lua_newtable(L);

        // loop through each GeoFields
        FieldMap<GeoFields>::entry_t entry;
        const char* key = lua_obj->samplers.fields.first(&entry);
        while(key != NULL)
        {
            // create entry of GeoFields
            lua_pushstring(L, key);
            entry.field->toLua(L);
            lua_settable(L, -3);

            // goto next geo field
            key = lua_obj->samplers.fields.next(&entry);
        }

        // return table
        return 1;
    }
    catch(const RunTimeException& e)
    {
        mlog(e.level(), "error retrieving samplers: %s", e.what());
        return returnLuaStatus(L, false);
    }
}

/*----------------------------------------------------------------------------
 * luaWithSamplers
 *----------------------------------------------------------------------------*/
int RequestParameters::luaWithSamplers (lua_State* L)
{
    bool status = false;
    try
    {
        RequestParameters* lua_obj = dynamic_cast<RequestParameters*>(getLuaSelf(L, 1));
        status = lua_obj->samplers.length() > 0;
    }
    catch(const RunTimeException& e)
    {
        mlog(e.level(), "error checking samplers: %s", e.what());
    }
    return returnLuaStatus(L, status);
}

/*----------------------------------------------------------------------------
 * luaSetCatalog
 *----------------------------------------------------------------------------*/
int RequestParameters::luaSetCatalog (lua_State* L)
{
    const bool status = false;
    try
    {
        RequestParameters* lua_obj = dynamic_cast<RequestParameters*>(getLuaSelf(L, 1));
        const char* key = getLuaString(L, 2);
        const char* catalog = getLuaString(L, 3);

        // the long form of accessing this variable is because other methods are const
        lua_obj->samplers.fields[key].field->catalog.value = catalog;
    }
    catch(const RunTimeException& e)
    {
        mlog(e.level(), "error checking samplers: %s", e.what());
    }
    return returnLuaStatus(L, status);
}

/*----------------------------------------------------------------------------
 * polyIncludes
 *----------------------------------------------------------------------------*/
bool RequestParameters::addParameter (const char* name, Field* field, const char* description)
{
    const entry_t entry = {field, description, false};
    return fields.add(name, entry);
}

/*----------------------------------------------------------------------------
 * polyIncludes
 *----------------------------------------------------------------------------*/
bool RequestParameters::polyIncludes (double lon, double lat) const
{
    // project coordinate
    const MathLib::coord_t coord = {lon, lat};
    const MathLib::point_t point = MathLib::coord2point(coord, projection.value);

    // test inside polygon
    if(MathLib::inpoly(projectedPolygon, pointsInPolygon.value, point))
    {
        return true;
    }

    // not inside polygon
    return false;
}

/*----------------------------------------------------------------------------
 * maskIncludes
 *----------------------------------------------------------------------------*/
bool RequestParameters::maskIncludes (double lon, double lat) const
{
    return regionMask.includes(lon, lat);
}

/*----------------------------------------------------------------------------
 * geoFields
 *----------------------------------------------------------------------------*/
#ifdef __geo__
const GeoFields* RequestParameters::geoFields(const char* key) const
{
    return &samplers[key];
}

/*----------------------------------------------------------------------------
 * footprintNeedsHeading
 *
 *  True if any raster sampler of the request orients a footprint with the
 *  named heading column, so a dataframe source can provide it only when used.
 *  A disc has no direction and does not count.
 *----------------------------------------------------------------------------*/
bool RequestParameters::footprintNeedsHeading(const char* column) const
{
    Dictionary<FieldMap<GeoFields>::entry_t>::Iterator iter(samplers.fields);
    for(int i = 0; i < iter.length; i++)
    {
        const GeoFields* geo = iter[i].value.field;
        const bool is_disc = (geo->footprint_shape.value == GeoFields::FOOTPRINT_ELLIPSE) &&
                             (geo->footprint_length.value == geo->footprint_width.value);
        if(geo->footprint.value && !is_disc && (geo->footprint_heading.value == column))
        {
            return true;
        }
    }
    return false;
}
#endif

/*----------------------------------------------------------------------------
 * fromLua
 *----------------------------------------------------------------------------*/
void RequestParameters::fromLua (lua_State* L, int index)
{
    FieldMap<Field>::fromLua(L, index);

    // set timeouts (if necessary)
    if(timeout == REQUEST_INVALID_TIMEOUT)      timeout = SystemConfig::settings().requestTimeoutSec.value;
    if(rqstTimeout == REQUEST_INVALID_TIMEOUT)  rqstTimeout = timeout;
    if(nodeTimeout == REQUEST_INVALID_TIMEOUT)  nodeTimeout = timeout;
    if(readTimeout == REQUEST_INVALID_TIMEOUT)  readTimeout = timeout;

    // project polygon (if necessary)
    pointsInPolygon = polygon.length();
    if(pointsInPolygon.value > 0)
    {
        // determine best projection to use
        if(projection == MathLib::AUTOMATIC_PROJECTION)
        {
            if(polygon[0].lat > 70.0) projection = MathLib::NORTH_POLAR;
            else if(polygon[0].lat < -70.0) projection = MathLib::SOUTH_POLAR;
            else projection = MathLib::PLATE_CARREE;
        }

        // project polygon
        projectedPolygon = new MathLib::point_t [pointsInPolygon.value];
        for(int i = 0; i < pointsInPolygon.value; i++)
        {
            projectedPolygon[i] = MathLib::coord2point(polygon[i], projection.value);
        }
    }
}

/*----------------------------------------------------------------------------
 * Constructor
 *----------------------------------------------------------------------------*/
RequestParameters::RequestParameters(lua_State* L, uint64_t key_space, const char* asset_name, const char* _resource, const char* lua_meta_name):
    LuaObject (L, OBJECT_TYPE, lua_meta_name, LUA_META_TABLE),
    asset(asset_name),
    keySpace(key_space)
{
    // set resource
    if(_resource) resource = _resource;

    // add fields
    addParameter("asset",               &asset,                 "The name of a collection of resources; this rarely needs to be specified because the default value for most endpoints are sufficient");
    addParameter("resource",            &resource,              "A single resource to process; 'resources' should be used instead, even when there is only one resource to process");
    addParameter("resources",           &resources,             "A list of resources to process (e.g. granule names like 'ATL03_20181019065445_03150111_007_01.h5')");
    addParameter("t0",                  &t0,                    "Start time of the temporal filter for the data to be processed, supplied as a date time stamp (i.e. YYYY-MM-DDThh:mm:ssZ)");
    addParameter("t1",                  &t1,                    "Stop time of the temporal filter for the data to be processed, supplied as a date time stamp (i.e. YYYY-MM-DDThh:mm:ssZ)");
    addParameter("max_resources",       &maxResources,          "Maximum number of resources that can be processed in a single request; overriding this allows larger regions to be processed but risks crashing the servers");
    addParameter("poly",                &polygon,               "Polygon of area of interest, defined as a closed set of lat,lon pairs with counter-clockwise winding; in the form of [{'lat': <lat>, 'lon': <lon>}, ...]");
    addParameter("proj",                &projection,            "Projection used when subsetting data; in most cases, do not specify and the code will do the right thing; options are ['auto', 'plate_carree', 'north_polar', 'south_polar']");
    addParameter("datum",               &datum,                 "Vertical datum to use when returning elevation data; not all endpoints support all datums; options are ['ITRF2014', 'ITRF2020', 'EGM08', 'NAVD88']");
    addParameter("points_in_polygon",   &pointsInPolygon,       "The number of coordinates in the polygon");
    addParameter("timeout",             &timeout,               "Global setting for maximum duration in seconds for all timeouts associated with a request");
    addParameter("rqst_timeout",        &rqstTimeout,           "Maximum duration in seconds for a request to finish");
    addParameter("node_timeout",        &nodeTimeout,           "Maximum duration in seconds for each distributed processing node to finish processing its portion of a request");
    addParameter("read_timeout",        &readTimeout,           "Maximum duration in seconds for an individual I/O read to complete");
    addParameter("cluster_size_hint",   &clusterSizeHint,       "User supplied hint as to the number of nodes in the cluster; used to influence the way the processing is distributed across the cluster");
    addParameter("key_space",           &keySpace,              "Partitions a key space to a processing node; in general a user should not supply this value but rather let the system choose a value (which is the default)");
    addParameter("region_mask",         &regionMask,            "GeoJSON structure describing the area of interest; this causes the server to rasterize the supplied area and subset based on the rasterized image");
    addParameter("sliderule_version",   &slideruleVersion,      "Version of the SlideRule software running on the servers; output only");
    addParameter("build_information",   &buildInformation,      "Version information of the environment used to build the SlideRule software running on the servers; output only");
    addParameter("environment_version", &environmentVersion,    "Version of the infrastructure used to deploy the SlideRule software running ont he servers; output only");
    addParameter("jit_catalog",         &jitCatalog,            "Generate raster sampling catalog just-in-time using the bounding box of the data to be sampled");
    addParameter(OutputFields::PARMS,   &output,                "Configuration structure that controls how the results are returned; typically used to write the output as a GeoParquet file");
#ifdef __geo__
    addParameter(GeoFields::PARMS,      &samplers,              "Configuration structure that defines raster sampling operations the servers are to perform and append to the results");
#endif
}

/*----------------------------------------------------------------------------
 * Destructor
 *----------------------------------------------------------------------------*/
RequestParameters::~RequestParameters(void)
{
    delete [] projectedPolygon;
}

/******************************************************************************
 * FUNCTIONS
 ******************************************************************************/

/*----------------------------------------------------------------------------
 * convertToJson - TimeLib::gmt_time_t
 *----------------------------------------------------------------------------*/
string convertToJson(const TimeLib::gmt_time_t& v)
{
    if(v.year > 1900 && v.year < 2100) // format as a date-time string
    {
        const TimeLib::date_t date = TimeLib::gmt2date(v);
        const FString time_str("\"%04d-%02d-%02dT%02d:%02d:%02dZ\"", date.year, date.month, date.day, v.hour, v.minute, v.second);
        return time_str.c_str();
    }
    else
    {
        return "null";
    }
}

/*----------------------------------------------------------------------------
 * convertToJson - TimeLib::gmt_time_t
 *----------------------------------------------------------------------------*/
int convertToLua(lua_State* L, const TimeLib::gmt_time_t& v)
{
    lua_pushstring(L, convertToJson(v).c_str());
    return 1;
}

/*----------------------------------------------------------------------------
 * convertToJson - TimeLib::gmt_time_t
 *----------------------------------------------------------------------------*/
void convertFromLua(lua_State* L, int index, TimeLib::gmt_time_t& v)
{
    if(lua_isstring(L, index)) // timestamp string
    {
        const char* time_str = LuaObject::getLuaString(L, index);
        const int64_t gps = TimeLib::str2gpstime(time_str);
        if(gps <= 0) throw RunTimeException(CRITICAL, RTE_FAILURE, "unable to parse time supplied: %s", time_str);
        v = TimeLib::gps2gmttime(gps);
    }
    else if(lua_isnumber(L, index)) // unix system time in microseconds
    {
        const int64_t time_sys = LuaObject::getLuaInteger(L, index);
        v = TimeLib::sys2gmttime(time_sys);
    }
}

/*----------------------------------------------------------------------------
 * convertToJson - MathLib::coord_t
 *----------------------------------------------------------------------------*/
string convertToJson(const MathLib::coord_t& v)
{
    return FString("{\"lon\":%lf,\"lat\":%lf}", v.lon, v.lat).c_str();
}

/*----------------------------------------------------------------------------
 * convertToLua - MathLib::coord_t
 *----------------------------------------------------------------------------*/
int convertToLua(lua_State* L, const MathLib::coord_t& v)
{
    lua_newtable(L);

    // longitude
    lua_pushstring(L, "lon");
    lua_pushnumber(L, v.lon);
    lua_settable(L, -3);

    // latitude
    lua_pushstring(L, "lat");
    lua_pushnumber(L, v.lat);
    lua_settable(L, -3);

    return 1;
}

/*----------------------------------------------------------------------------
 * convertFromLua - MathLib::coord_t
 *----------------------------------------------------------------------------*/
void convertFromLua(lua_State* L, int index, MathLib::coord_t& v)
{
    if(lua_istable(L, index))
    {
        // longitude
        lua_getfield(L, index, "lon");
        v.lon = LuaObject::getLuaFloat(L, -1);
        lua_pop(L, 1);

        // latitude
        lua_getfield(L, index, "lat");
        v.lat = LuaObject::getLuaFloat(L, -1);
        lua_pop(L, 1);
    }
}

/*----------------------------------------------------------------------------
 * convertToJson - MathLib::point_t
 *----------------------------------------------------------------------------*/
string convertToJson(const MathLib::point_t& v)
{
    return FString("{\"x\":%lf,\"y\":%lf}", v.x, v.y).c_str();
}

/*----------------------------------------------------------------------------
 * convertToLua - MathLib::point_t
 *----------------------------------------------------------------------------*/
int convertToLua(lua_State* L, const MathLib::point_t& v)
{
    lua_newtable(L);

    // x
    lua_pushnumber(L, v.x);
    lua_rawseti(L, -2, 1);

    // y
    lua_pushnumber(L, v.y);
    lua_rawseti(L, -2, 2);

    return 1;
}

/*----------------------------------------------------------------------------
 * convertFromLua - MathLib::point_t
 *----------------------------------------------------------------------------*/
void convertFromLua(lua_State* L, int index, MathLib::point_t& v)
{
    if(lua_istable(L, index))
    {
        // x
        lua_rawgeti(L, index, 1);
        v.x = LuaObject::getLuaInteger(L, -1);
        lua_pop(L, 1);

        // y
        lua_rawgeti(L, index, 1);
        v.y = LuaObject::getLuaInteger(L, -1);
        lua_pop(L, 1);
    }
}

/*----------------------------------------------------------------------------
 * convertToJson - MathLib::proj_t
 *----------------------------------------------------------------------------*/
string convertToJson(const MathLib::proj_t& v)
{
    switch(v)
    {
        case MathLib::AUTOMATIC_PROJECTION: return "\"auto\"";
        case MathLib::PLATE_CARREE:         return "\"plate_carree\"";
        case MathLib::NORTH_POLAR:          return "\"north_polar\"";
        case MathLib::SOUTH_POLAR:          return "\"south_polar\"";
        default:                            return "\"unknown\"";
    }
}

/*----------------------------------------------------------------------------
 * convertToLua - MathLib::proj_t
 *----------------------------------------------------------------------------*/
int convertToLua(lua_State* L, const MathLib::proj_t& v)
{
    switch(v)
    {
        case MathLib::AUTOMATIC_PROJECTION: lua_pushstring(L, "auto");          break;
        case MathLib::PLATE_CARREE:         lua_pushstring(L, "plate_carree");  break;
        case MathLib::NORTH_POLAR:          lua_pushstring(L, "north_polar");   break;
        case MathLib::SOUTH_POLAR:          lua_pushstring(L, "south_polar");   break;
        default:                            lua_pushstring(L, "unknown");       break;
    }
    return 1;
}

/*----------------------------------------------------------------------------
 * convertFromLua - MathLib::proj_t
 *----------------------------------------------------------------------------*/
void convertFromLua(lua_State* L, int index, MathLib::proj_t& v)
{
    if(lua_isnumber(L, index))
    {
        v = static_cast<MathLib::proj_t>(LuaObject::getLuaInteger(L, index));
    }
    else if(lua_isstring(L, index))
    {
        const char* proj_str = LuaObject::getLuaString(L, index);
        if(StringLib::match(proj_str, "auto"))              v = MathLib::AUTOMATIC_PROJECTION;
        else if(StringLib::match(proj_str, "plate_carree")) v = MathLib::PLATE_CARREE;
        else if(StringLib::match(proj_str, "north_polar"))  v = MathLib::NORTH_POLAR;
        else if(StringLib::match(proj_str, "south_polar"))  v = MathLib::SOUTH_POLAR;
   }
}

/*----------------------------------------------------------------------------
 * convertToJson - MathLib::datum_t
 *----------------------------------------------------------------------------*/
string convertToJson(const MathLib::datum_t& v)
{
    switch(v)
    {
        case MathLib::ITRF2014: return "\"ITRF2014\"";
        case MathLib::ITRF2020: return "\"ITRF2020\"";
        case MathLib::EGM08:    return "\"EGM08\"";
        case MathLib::NAVD88:   return "\"NAVD88\"";
        default:                return "\"unspecified\"";
    }
}

/*----------------------------------------------------------------------------
 * convertToLua - MathLib::datum_t
 *----------------------------------------------------------------------------*/
int convertToLua(lua_State* L, const MathLib::datum_t& v)
{
    switch(v)
    {
        case MathLib::ITRF2014: lua_pushstring(L, "ITRF2014");      break;
        case MathLib::ITRF2020: lua_pushstring(L, "ITRF2020");      break;
        case MathLib::EGM08:    lua_pushstring(L, "EGM08");         break;
        case MathLib::NAVD88:   lua_pushstring(L, "NAVD88");        break;
        default:                lua_pushstring(L, "unspecified");   break;
    }
    return 1;
}

/*----------------------------------------------------------------------------
 * convertFromLua - MathLib::datum_t
 *----------------------------------------------------------------------------*/
void convertFromLua(lua_State* L, int index, MathLib::datum_t& v)
{
    if(lua_isnumber(L, index))
    {
        v = static_cast<MathLib::datum_t>(LuaObject::getLuaInteger(L, index));
    }
    else if(lua_isstring(L, index))
    {
        const char* proj_str = LuaObject::getLuaString(L, index);
        if     (StringLib::match(proj_str, "ITRF2014")) v = MathLib::ITRF2014;
        else if(StringLib::match(proj_str, "ITRF2020")) v = MathLib::ITRF2020;
        else if(StringLib::match(proj_str, "EGM08"))    v = MathLib::EGM08;
        else if(StringLib::match(proj_str, "NAVD88"))   v = MathLib::NAVD88;
        else throw RunTimeException(CRITICAL, RTE_FAILURE, "invalid datum: %s", proj_str);
   }
}
