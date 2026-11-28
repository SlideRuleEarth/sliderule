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

#include <gdal.h>
#include <cmath>

#include "OsApi.h"
#include "RequestParameters.h"
#include "GeoFields.h"

/******************************************************************************
 * STATIC DATA
 ******************************************************************************/

const char* GeoFields::PARMS = "samples";
const char* GeoFields::DEFAULT_KEY = "default";
const char* GeoFields::TRACK_HEADING = "track_heading";

const char* GeoFields::NEARESTNEIGHBOUR_ALGO_STR = "NearestNeighbour";
const char* GeoFields::BILINEAR_ALGO_STR         = "Bilinear";
const char* GeoFields::CUBIC_ALGO_STR            = "Cubic";
const char* GeoFields::CUBICSPLINE_ALGO_STR      = "CubicSpline";
const char* GeoFields::LANCZOS_ALGO_STR          = "Lanczos";
const char* GeoFields::AVERAGE_ALGO_STR          = "Average";
const char* GeoFields::MODE_ALGO_STR             = "Mode";
const char* GeoFields::GAUSS_ALGO_STR            = "Gauss";

/******************************************************************************
 * CLASS METHODS
 ******************************************************************************/

/*----------------------------------------------------------------------------
 * luaCreate - create(<parameter table>)
 *----------------------------------------------------------------------------*/
int GeoFields::luaCreate (lua_State* L)
{
    RequestParameters* request_fields = NULL;
    try
    {
        request_fields = new RequestParameters(L, 0, NULL, NULL);
        GeoFields* geo_fields = new GeoFields();
        request_fields->samplers.add(GeoFields::DEFAULT_KEY, geo_fields, NULL);
        geo_fields->fromLua(L, 1);
        return LuaObject::createLuaObject(L, request_fields);
    }
    catch(const RunTimeException& e)
    {
        mlog(e.level(), "Error creating request parameters with default geo fields: %s", e.what());
        delete request_fields;
        lua_pushnil(L);
        return 1;
    }
}

/*----------------------------------------------------------------------------
 * fromLua
 *----------------------------------------------------------------------------*/
void GeoFields::fromLua (lua_State* L, int index)
{
    FieldMap<Field>::fromLua(L, index);

    /* Sampling Radius */
    if(sampling_radius.value < 0)
    {
        throw RunTimeException(CRITICAL, RTE_FAILURE, "invalid sampling radius: %d:", sampling_radius.value);
    }

    /* Footprint: the size has no default, so a footprint request must supply it */
    if(footprint.value)
    {
        if(!(footprint_length.value > 0.0) || !(footprint_width.value > 0.0) ||
           !std::isfinite(footprint_length.value) || !std::isfinite(footprint_width.value))
        {
            throw RunTimeException(CRITICAL, RTE_FAILURE, "footprint requires footprint_length and footprint_width greater than zero (meters): %lf, %lf", footprint_length.value, footprint_width.value);
        }
        if(!(footprint_min_coverage.value >= 0.0) || !(footprint_min_coverage.value <= 1.0))
        {
            throw RunTimeException(CRITICAL, RTE_FAILURE, "invalid footprint_min_coverage (must be in [0, 1]): %lf", footprint_min_coverage.value);
        }
    }

    /* Start Time */
    if(!t0.value.empty())
    {
        const int64_t gps = TimeLib::str2gpstime(t0.value.c_str());
        if(gps <= 0) throw RunTimeException(CRITICAL, RTE_FAILURE, "unable to parse time supplied: %s", t0.value.c_str());
        start_time = TimeLib::gps2gmttime(gps);
        filter_time = true;
        const TimeLib::date_t start_date = TimeLib::gmt2date(start_time);
        mlog(DEBUG, "Setting t0 to %04d-%02d-%02dT%02d:%02d:%02dZ", start_date.year, start_date.month, start_date.day, start_time.hour, start_time.minute, start_time.second);
    }

    /* Stop Time */
    if(!t1.value.empty())
    {
        const int64_t gps = TimeLib::str2gpstime(t1.value.c_str());
        if(gps <= 0) throw RunTimeException(CRITICAL, RTE_FAILURE, "unable to parse time supplied: %s", t1.value.c_str());
        stop_time = TimeLib::gps2gmttime(gps);
        filter_time = true;
        const TimeLib::date_t stop_date = TimeLib::gmt2date(stop_time);
        mlog(DEBUG, "Setting t1 to %04d-%02d-%02dT%02d:%02d:%02dZ", stop_date.year, stop_date.month, stop_date.day, stop_time.hour, stop_time.minute, stop_time.second);
    }

    /* Start and Stop Time Special Cases */
    if(!t0.value.empty() && t1.value.empty()) // only start time supplied
    {
        const int64_t now = TimeLib::gpstime();
        stop_time = TimeLib::gps2gmttime(now);
        const TimeLib::date_t stop_date = TimeLib::gmt2date(stop_time);
        mlog(DEBUG, "Setting t1 to %04d-%02d-%02dT%02d:%02d:%02dZ", stop_date.year, stop_date.month, stop_date.day, stop_time.hour, stop_time.minute, stop_time.second);
    }
    else if(t0.value.empty() && !t1.value.empty()) // only stop time supplied
    {
        const int64_t gps_epoch = 0;
        start_time = TimeLib::gps2gmttime(gps_epoch);
        const TimeLib::date_t start_date = TimeLib::gmt2date(start_time);
        mlog(DEBUG, "Setting t0 to %04d-%02d-%02dT%02d:%02d:%02dZ", start_date.year, start_date.month, start_date.day, start_time.hour, start_time.minute, start_time.second);
    }

    /* Closest Time Filter */
    if(!tc.value.empty())
    {
        const int64_t gps = TimeLib::str2gpstime(tc.value.c_str());
        if(gps <= 0) throw RunTimeException(CRITICAL, RTE_FAILURE, "unable to parse time supplied: %s", tc.value.c_str());
        filter_closest_time = true;
        closest_time = TimeLib::gps2gmttime(gps);
        const TimeLib::date_t closest_date = TimeLib::gmt2date(closest_time);
        mlog(DEBUG, "Setting closest time to %04d-%02d-%02dT%02d:%02d:%02dZ", closest_date.year, closest_date.month, closest_date.day, closest_time.hour, closest_time.minute, closest_time.second);
    }

    /* Day Of Year Range Filter */
    if(!doy_range.value.empty())
    {
        int start_pos = 0;

        /* Do we keep in range 'dd:dd' or remove '!dd:dd' */
        if(doy_range.value[0] == '!')
        {
            doy_keep_inrange = false;
            start_pos++;
        }
        if(!TimeLib::str2doyrange(doy_range.value.substr(start_pos).c_str(), doy_start, doy_end))
            throw RunTimeException(CRITICAL, RTE_FAILURE, "unable to parse day of year range supplied: %s", doy_range.value.substr(start_pos).c_str());

        if((doy_start > doy_end) || (doy_start == doy_end) ||
            (doy_start < 1 || doy_start > 366) ||
            (doy_end   < 1 || doy_end   > 366))
            throw RunTimeException(CRITICAL, RTE_FAILURE, "invalid day of year range: %d:%d", doy_start, doy_end);

        filter_doy_range = true;
        mlog(DEBUG, "Setting day of year to %02d:%02d, doy_keep_inrange: %s", doy_start, doy_end, doy_keep_inrange ? "true" : "false");
    }
}

/*----------------------------------------------------------------------------
 * Constructor
 *----------------------------------------------------------------------------*/
GeoFields::GeoFields (void):
    FieldMap<Field> ({
        {"algorithm",           &sampling_algo,         "Algorithm to use to sample the raster"},
        {"radius",              &sampling_radius,       "The size of the kernel (meters) when sampling a raster; the size of the region (meters) for zonal statistics"},
        {"t0",                  &t0,                    "start time for filtering rasters to be sampled (format %Y-%m-%dT%H:%M:%SZ, e.g. 2018-10-13T00:00:00Z)"},
        {"t1",                  &t1,                    "stop time for filtering rasters to be sampled (format %Y-%m-%dT%H:%M:%SZ, e.g. 2018-10-13T00:00:00Z)"},
        {"closest_time",        &tc,                    "time used to filter rasters to be sampled; only the raster that is closest in time to the provided time will be sampled - can be multiple rasters if they all share the same time (format %Y-%m-%dT%H:%M:%SZ, e.g. 2018-10-13T00:00:00Z)"},
        {"zonal_stats",         &zonal_stats,           "boolean whether to calculate and return zonal statistics for the region around the location being sampled"},
        {"slope_aspect",        &slope_aspect,          "boolean whether to calculate slope and aspect for the region around the location being sampled"},
        {"slope_scale_length",  &slope_scale_length,    "the size of the region (meters) to use when calculating the slope and aspect"},
        {"footprint",           &footprint,             "boolean whether to calculate the area-weighted mean of the raster over a footprint centered on the location being sampled"},
        {"footprint_shape",     &footprint_shape,       "shape of the footprint: rectangle or ellipse (an ellipse with equal length and width is a disc and needs no heading)"},
        {"footprint_length",    &footprint_length,      "size of the footprint (meters) along the heading; the diameter of a disc; required when footprint is enabled"},
        {"footprint_width",     &footprint_width,       "size of the footprint (meters) across the heading; required when footprint is enabled"},
        {"footprint_heading",   &footprint_heading,     "name of the dataframe column that holds the heading of each point in degrees east of true north"},
        {"footprint_min_coverage", &footprint_min_coverage, "fraction [0, 1] of the footprint that must fall on valid pixels, below which the footprint value is NaN"},
        {"with_flags",          &flags_file,            "boolean whether to include auxiliary information about the sampled pixel in the form of a 32-bit flag"},
        {"substr",              &url_substring,         "substring filter for rasters to be sampled; the raster will only be sampled if the name of the raster includes the provided substring (useful for datasets that have multiple rasters for a given geolocation to be sampled)"},
        {"use_poi_time",        &use_poi_time,          "overrides the 'closest_time' setting (or provides one if not set) with the time associated with the point of interest being sampled"},
        {"doy_range",           &doy_range,             "day of year range to seasonally filter data"},
        {"sort_by_index",       &sort_by_index,         "maintain a spatially sorted index of rasters for optimized sampling performance"},
        {"force_single_sample", &force_single_sample,   "forces the sampling code to select (or generate) a single value for the returned sample values; this has the result of changing the column type of the returned dataframe from being a list to being a single double-precision element; the available options are: first, last, min, max, mean, median; note that when mean or median are selected, the only valid sampled data returned is 'value', all other sample columns should be ignored"},
        {"target_crs",          &target_crs,            "override the CRS of the raster dataset being sampled"},
        {"proj_pipeline",       &proj_pipeline,         "override the PROJ pipeline used to transform the source dataset into the CRS of the target dataset CRS to sample that dataset"},
        {"url",                 &url,                   "user provided URL of a raster dataset to sample"},
        {"aoi_bbox",            &aoi_bbox,              "area of interest bounding box to help PROJ select the best transform"},
        {"catalog",             &catalog,               "geojson formatted stac query response (obtained through the `sliderule.earthdata.stac()` Python API)"},
        {"bands",               &bands,                 "list of bands to read out of the raster, or a predefined algorithm that combines bands for a given dataset"},
        {"elevation_bands",     &elevation_bands,       "list of bands that should be treated as elevation bands which allows a 3D transform to be applied"},
        {"asset",               &asset,                 "Name of the raster asset that is being sampled"}
    }),
    filter_time(false),
    filter_doy_range(false),
    doy_keep_inrange{true},
    doy_start{0},
    doy_end{0},
    filter_closest_time(false),
    closest_time{0,0,0,0,0,0},
    start_time{0,0,0,0,0,0},
    stop_time{0,0,0,0,0,0}
{
}

/*----------------------------------------------------------------------------
 * sserror2str
 *----------------------------------------------------------------------------*/
string GeoFields::sserror2str(uint32_t error)
{
    string errorStr;

    if(error == SS_NO_ERRORS)
    {
        errorStr = "SS_NO_ERRORS";
        return errorStr;
    }
    if(error & SS_MEMPOOL_ERROR)
    {
        errorStr += "SS_MEMPOOL_ERROR, ";
    }
    if(error & SS_OUT_OF_BOUNDS_ERROR)
    {
        errorStr += "SS_OUT_OF_BOUNDS_ERROR, ";
    }
    if(error & SS_READ_ERROR)
    {
        errorStr += "SS_READ_ERROR, ";
    }
    if(error & SS_WRITE_ERROR)
    {
        errorStr += "SS_WRITE_ERROR, ";
    }
    if(error & SS_SUBRASTER_ERROR)
    {
        errorStr += "SS_SUBRASTER_ERROR, ";
    }
    if(error & SS_INDEX_FILE_ERROR)
    {
        errorStr += "SS_INDEX_FILE_ERROR, ";
    }
    if(error & SS_RESOURCE_LIMIT_ERROR)
    {
        errorStr += "SS_RESOURCE_LIMIT_ERROR, ";
    }
    if(error & SS_RUNTIME_ERROR)
    {
        errorStr += "SS_RUNTIME_ERROR, ";
    }

    /* Remove the last ", " if it exists */
    if (errorStr.size() >= 2 && errorStr[errorStr.size() - 2] == ',')
    {
        errorStr.resize(errorStr.size() - 2);
    }
    return errorStr;
}

/******************************************************************************
 * FUNCTIONS
 ******************************************************************************/

/*----------------------------------------------------------------------------
 * convertToJson - GeoFields::bbox_t
 *----------------------------------------------------------------------------*/
string convertToJson(const GeoFields::bbox_t& v)
{
    return FString("[%lf, %lf, %lf, %lf]", v.lon_min, v.lat_min, v.lon_max, v.lat_max).c_str();
}

/*----------------------------------------------------------------------------
 * convertToLua - GeoFields::bbox_t
 *----------------------------------------------------------------------------*/
int convertToLua(lua_State* L, const GeoFields::bbox_t& v)
{
    lua_newtable(L);

    // lon_min
    lua_pushnumber(L, v.lon_min);
    lua_rawseti(L, -2, 1);

    // lat_min
    lua_pushnumber(L, v.lat_min);
    lua_rawseti(L, -2, 2);

    // lon_max
    lua_pushnumber(L, v.lon_max);
    lua_rawseti(L, -2, 2);

    // lat_max
    lua_pushnumber(L, v.lat_max);
    lua_rawseti(L, -2, 2);

    return 1;
}

/*----------------------------------------------------------------------------
 * convertFromLua - GeoFields::bbox_t
 *----------------------------------------------------------------------------*/
void convertFromLua(lua_State* L, int index, GeoFields::bbox_t& v)
{
    if(lua_istable(L, index))
    {
        const int num_points = lua_rawlen(L, index);
        if(num_points == 4)
        {
            // lon_min
            lua_rawgeti(L, index, 1);
            v.lon_min = LuaObject::getLuaFloat(L, -1);
            lua_pop(L, 1);

            // lat_min
            lua_rawgeti(L, index, 2);
            v.lat_min = LuaObject::getLuaFloat(L, -1);
            lua_pop(L, 1);

            // lon_max
            lua_rawgeti(L, index, 3);
            v.lon_max = LuaObject::getLuaFloat(L, -1);
            lua_pop(L, 1);

            // lat_max
            lua_rawgeti(L, index, 4);
            v.lat_max = LuaObject::getLuaFloat(L, -1);
            lua_pop(L, 1);
        }
        else
        {
            throw RunTimeException(CRITICAL, RTE_FAILURE, "bounding box must be supplied as a table of four points [lon_min, lat_min, lon_max, lat_max]");
        }
    }
    else
    {
        throw RunTimeException(CRITICAL, RTE_FAILURE, "bounding box must be supplied as a table [lon_min, lat_min, lon_max, lat_max]");
    }
}

/*----------------------------------------------------------------------------
 * convertToJson - GeoFields::sampling_algo_t
 *----------------------------------------------------------------------------*/
string convertToJson(const GeoFields::sampling_algo_t& v)
{
    switch(v)
    {
        case GeoFields::NEARESTNEIGHBOUR_ALGO: return "\"NearestNeighbour\"";
        case GeoFields::BILINEAR_ALGO:         return "\"Bilinear\"";
        case GeoFields::CUBIC_ALGO:            return "\"Cubic\"";
        case GeoFields::CUBICSPLINE_ALGO:      return "\"CubicSpline\"";
        case GeoFields::LANCZOS_ALGO:          return "\"Lanczos\"";
        case GeoFields::AVERAGE_ALGO:          return "\"Average\"";
        case GeoFields::MODE_ALGO:             return "\"Mode\"";
        case GeoFields::GAUSS_ALGO:            return "\"Gauss\"";
        default: throw RunTimeException(CRITICAL, RTE_FAILURE, "Unknown sampling algorithm: %d", static_cast<int>(v));
    }
}

/*----------------------------------------------------------------------------
 * convertToLua - GeoFields::sampling_algo_t
 *----------------------------------------------------------------------------*/
int convertToLua(lua_State* L, const GeoFields::sampling_algo_t& v)
{
    switch(v)
    {
        case GeoFields::NEARESTNEIGHBOUR_ALGO: lua_pushstring(L, "NearestNeighbour");   break;
        case GeoFields::BILINEAR_ALGO:         lua_pushstring(L, "Bilinear");           break;
        case GeoFields::CUBIC_ALGO:            lua_pushstring(L, "Cubic");              break;
        case GeoFields::CUBICSPLINE_ALGO:      lua_pushstring(L, "CubicSpline");        break;
        case GeoFields::LANCZOS_ALGO:          lua_pushstring(L, "Lanczos");            break;
        case GeoFields::AVERAGE_ALGO:          lua_pushstring(L, "Average");            break;
        case GeoFields::MODE_ALGO:             lua_pushstring(L, "Mode");               break;
        case GeoFields::GAUSS_ALGO:            lua_pushstring(L, "Gauss");              break;
        default: throw RunTimeException(CRITICAL, RTE_FAILURE, "Unknown sampling algorithm: %d", static_cast<int>(v));
    }

    return 1;
}

/*----------------------------------------------------------------------------
 * convertFromLua - GeoFields::sampling_algo_t
 *----------------------------------------------------------------------------*/
void convertFromLua(lua_State* L, int index, GeoFields::sampling_algo_t& v)
{
    if(lua_isstring(L, index))
    {
        const char* str = LuaObject::getLuaString(L, index);
        if      (StringLib::match(str, "NearestNeighbour")) v = GeoFields::NEARESTNEIGHBOUR_ALGO;
        else if (StringLib::match(str, "Bilinear"))         v = GeoFields::BILINEAR_ALGO;
        else if (StringLib::match(str, "Cubic"))            v = GeoFields::CUBIC_ALGO;
        else if (StringLib::match(str, "CubicSpline"))      v = GeoFields::CUBICSPLINE_ALGO;
        else if (StringLib::match(str, "Lanczos"))          v = GeoFields::LANCZOS_ALGO;
        else if (StringLib::match(str, "Average"))          v = GeoFields::AVERAGE_ALGO;
        else if (StringLib::match(str, "Mode"))             v = GeoFields::MODE_ALGO;
        else if (StringLib::match(str, "Gauss"))            v = GeoFields::GAUSS_ALGO;
        else throw RunTimeException(CRITICAL, RTE_FAILURE, "Unknown sampling algorithm: %s", str);
    }
    else
    {
        v = static_cast<GeoFields::sampling_algo_t>(LuaObject::getLuaInteger(L, index));
        switch(v)
        {
            case GeoFields::NEARESTNEIGHBOUR_ALGO: break; // valid value
            case GeoFields::BILINEAR_ALGO:         break; // valid value
            case GeoFields::CUBIC_ALGO:            break; // valid value
            case GeoFields::CUBICSPLINE_ALGO:      break; // valid value
            case GeoFields::LANCZOS_ALGO:          break; // valid value
            case GeoFields::AVERAGE_ALGO:          break; // valid value
            case GeoFields::MODE_ALGO:             break; // valid value
            case GeoFields::GAUSS_ALGO:            break; // valid value
            default: throw RunTimeException(CRITICAL, RTE_FAILURE, "Unknown sampling algorithm: %d", v);
        }
    }
}

/*----------------------------------------------------------------------------
 * convertToJson - GeoFields::single_sample_option_t
 *----------------------------------------------------------------------------*/
string convertToJson(const GeoFields::single_sample_option_t& v)
{
    switch(v)
    {
        case GeoFields::SINGLE_SAMPLE_NA:       return "\"n/a\"";
        case GeoFields::SINGLE_SAMPLE_FIRST:    return "\"first\"";
        case GeoFields::SINGLE_SAMPLE_LAST:     return "\"last\"";
        case GeoFields::SINGLE_SAMPLE_MIN:      return "\"min\"";
        case GeoFields::SINGLE_SAMPLE_MAX:      return "\"max\"";
        case GeoFields::SINGLE_SAMPLE_MEAN:     return "\"mean\"";
        case GeoFields::SINGLE_SAMPLE_MEDIAN:   return "\"median\"";
        default: throw RunTimeException(CRITICAL, RTE_FAILURE, "Unknown single sample option: %d", static_cast<int>(v));
    }
}

/*----------------------------------------------------------------------------
 * convertToLua - GeoFields::single_sample_option_t
 *----------------------------------------------------------------------------*/
int convertToLua(lua_State* L, const GeoFields::single_sample_option_t& v)
{
    switch(v)
    {
        case GeoFields::SINGLE_SAMPLE_NA:       lua_pushstring(L, "n/a");       break;
        case GeoFields::SINGLE_SAMPLE_FIRST:    lua_pushstring(L, "first");     break;
        case GeoFields::SINGLE_SAMPLE_LAST:     lua_pushstring(L, "last");      break;
        case GeoFields::SINGLE_SAMPLE_MIN:      lua_pushstring(L, "min");       break;
        case GeoFields::SINGLE_SAMPLE_MAX:      lua_pushstring(L, "max");       break;
        case GeoFields::SINGLE_SAMPLE_MEAN:     lua_pushstring(L, "mean");      break;
        case GeoFields::SINGLE_SAMPLE_MEDIAN:   lua_pushstring(L, "median");    break;
        default: throw RunTimeException(CRITICAL, RTE_FAILURE, "Unknown single sample option: %d", static_cast<int>(v));
    }

    return 1;
}

/*----------------------------------------------------------------------------
 * convertFromLua - GeoFields::single_sample_option_t
 *----------------------------------------------------------------------------*/
void convertFromLua(lua_State* L, int index, GeoFields::single_sample_option_t& v)
{
    if(lua_isstring(L, index))
    {
        const char* str = LuaObject::getLuaString(L, index);
        if      (StringLib::match(str, "n/a"))      v = GeoFields::SINGLE_SAMPLE_NA;
        else if (StringLib::match(str, "first"))    v = GeoFields::SINGLE_SAMPLE_FIRST;
        else if (StringLib::match(str, "last"))     v = GeoFields::SINGLE_SAMPLE_LAST;
        else if (StringLib::match(str, "min"))      v = GeoFields::SINGLE_SAMPLE_MIN;
        else if (StringLib::match(str, "max"))      v = GeoFields::SINGLE_SAMPLE_MAX;
        else if (StringLib::match(str, "mean"))     v = GeoFields::SINGLE_SAMPLE_MEAN;
        else if (StringLib::match(str, "median"))   v = GeoFields::SINGLE_SAMPLE_MEDIAN;
        else throw RunTimeException(CRITICAL, RTE_FAILURE, "Unknown single sample option: %s", str);
    }
    else if(lua_isboolean(L, index))
    {
        const bool option = LuaObject::getLuaBoolean(L, index);
        if(option) v = GeoFields::SINGLE_SAMPLE_FIRST;
        else v = GeoFields::SINGLE_SAMPLE_NA;
    }
    else
    {
        v = static_cast<GeoFields::single_sample_option_t>(LuaObject::getLuaInteger(L, index));
        switch(v)
        {
            case GeoFields::SINGLE_SAMPLE_NA:       break; // valid value
            case GeoFields::SINGLE_SAMPLE_FIRST:    break; // valid value
            case GeoFields::SINGLE_SAMPLE_LAST:     break; // valid value
            case GeoFields::SINGLE_SAMPLE_MIN:      break; // valid value
            case GeoFields::SINGLE_SAMPLE_MAX:      break; // valid value
            case GeoFields::SINGLE_SAMPLE_MEAN:     break; // valid value
            case GeoFields::SINGLE_SAMPLE_MEDIAN:   break; // valid value
            default: throw RunTimeException(CRITICAL, RTE_FAILURE, "Unknown single sample option: %d", v);
        }
    }
}

/*----------------------------------------------------------------------------
 * convertToJson - GeoFields::footprint_shape_t
 *----------------------------------------------------------------------------*/
string convertToJson(const GeoFields::footprint_shape_t& v)
{
    switch(v)
    {
        case GeoFields::FOOTPRINT_RECTANGLE:    return "\"rectangle\"";
        case GeoFields::FOOTPRINT_ELLIPSE:      return "\"ellipse\"";
        default: throw RunTimeException(CRITICAL, RTE_FAILURE, "Unknown footprint shape: %d", static_cast<int>(v));
    }
}

/*----------------------------------------------------------------------------
 * convertToLua - GeoFields::footprint_shape_t
 *----------------------------------------------------------------------------*/
int convertToLua(lua_State* L, const GeoFields::footprint_shape_t& v)
{
    switch(v)
    {
        case GeoFields::FOOTPRINT_RECTANGLE:    lua_pushstring(L, "rectangle"); break;
        case GeoFields::FOOTPRINT_ELLIPSE:      lua_pushstring(L, "ellipse");   break;
        default: throw RunTimeException(CRITICAL, RTE_FAILURE, "Unknown footprint shape: %d", static_cast<int>(v));
    }

    return 1;
}

/*----------------------------------------------------------------------------
 * convertFromLua - GeoFields::footprint_shape_t
 *----------------------------------------------------------------------------*/
void convertFromLua(lua_State* L, int index, GeoFields::footprint_shape_t& v)
{
    const char* str = LuaObject::getLuaString(L, index);
    if      (StringLib::match(str, "rectangle"))    v = GeoFields::FOOTPRINT_RECTANGLE;
    else if (StringLib::match(str, "ellipse"))      v = GeoFields::FOOTPRINT_ELLIPSE;
    else throw RunTimeException(CRITICAL, RTE_FAILURE, "Unknown footprint shape: %s", str);
}
