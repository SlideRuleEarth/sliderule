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

#include "RasterSample.h"
#include "GdalRaster.h"
#include "RasterObject.h"
#include "TimeLib.h"
#include "SystemConfig.h"
#include "CredentialStore.h"

#include <algorithm>
#include <cmath>
#include <limits>
#include <uuid/uuid.h>
#include <cpl_conv.h>

/******************************************************************************
 * PUBLIC METHODS
 ******************************************************************************/

/*----------------------------------------------------------------------------
 * Constructor
 *----------------------------------------------------------------------------*/
GdalRaster::GdalRaster(const RasterObject* _robj, const string& _fileName,
                       double _gpsTime, uint64_t _fileId,
                       uint32_t _elevationBandsMask,
                       overrideGeoTransform_t gtf_cb, overrideCRS_t crs_cb,
                       bbox_t* aoi_bbox_override):
   robj       (_robj),
   parms      (NULL),
   gpsTime    (_gpsTime),
   fileId     (_fileId),
   transf     (NULL),
   overrideGeoTransform(gtf_cb),
   overrideCRS(crs_cb),
   fileName   (_fileName),
   dset       (NULL),
   elevationBandsMask(_elevationBandsMask),
   xsize      (0),
   ysize      (0),
   cellSize   (0),
   isGeographic(false),
   pixelDxMeters(0),
   pixelDyMeters(0),
   degDxFactor(0),
   degDyMeters(0),
   srcGeographic(false),
   srcSemiMajor(0),
   srcEccSquared(0),
   srcRadPerUnit(0),
   bbox       (),
   aoi_bbox   (), // override of parameters
   geoTransform(),
   invGeoTransform(),
   ssError    (SS_NO_ERRORS)
{
    if(robj == NULL)
        throw RunTimeException(CRITICAL, RTE_FAILURE, "RasterObject is NULL");

    parms = robj->getGeoParms();

    if(aoi_bbox_override)
    {
        aoi_bbox = *aoi_bbox_override;
    }
}

/*----------------------------------------------------------------------------
 * Destructor
 *----------------------------------------------------------------------------*/
GdalRaster::~GdalRaster(void)
{
    /*
     * Destroy the coordinate transformation before closing the dataset.
     * Some PROJ grid resources may be tied to the dataset; releasing the
     * transform first ensures they are still valid during teardown.
     */
    OGRCoordinateTransformation::DestroyCT(transf);
    transf = NULL;

    GDALClose((GDALDatasetH)dset);
    dset = NULL;
}

/*----------------------------------------------------------------------------
 * open
 *----------------------------------------------------------------------------*/
void GdalRaster::open(void)
{
    if(dset)
    {
        mlog(DEBUG, "Raster already opened: %s", fileName.c_str());
        return;
    }

    try
    {
        dset = static_cast<GDALDataset*>(GDALOpenEx(fileName.c_str(), GDAL_OF_RASTER | GDAL_OF_READONLY, NULL, NULL, NULL));
        if(dset == NULL) throw RunTimeException(CRITICAL, RTE_FAILURE, "Failed to open raster: %s:", fileName.c_str());

        mlog(DEBUG, "Opened %s", fileName.c_str());

        const int bandCount = dset->GetRasterCount();
        if (bandCount == 0)
        {
            throw RunTimeException(CRITICAL, RTE_FAILURE, "No bands found in raster: %s:", fileName.c_str());
        }

        if(bandCount > 32)
        {
            mlog(WARNING, "Raster has %d bands but elevation mask supports first 32 bands only: %s", bandCount, fileName.c_str());
        }

        /* Populate the mapping of band names to band numbers*/
        for (int i = 1; i <= bandCount; ++i)
        {
            GDALRasterBand* band = dset->GetRasterBand(i);
            CHECKPTR(band);

            const char* bandName = band->GetDescription();

            /* Only store bands that have valid names */
            if (bandName && StringLib::size(bandName) > 0)
            {
                bandMap[string(bandName)] = i;
            }
        }

        if(parms && parms->elevation_bands.length() > 0)
        {
            /*
            * Resolve request elevation bands only when dataset did not predeclare
            * a fixed elevation bands mask at construction time.
            */
            if(elevationBandsMask == 0U)
            {
                uint32_t resolvedMask = 0U;
                for(long i = 0; i < parms->elevation_bands.length(); i++)
                {
                    const string& bandSpec = parms->elevation_bands[i];
                    const int bandNum = getBandNumber(bandSpec);
                    if(bandNum <= 0)
                    {
                        throw RunTimeException(CRITICAL, RTE_FAILURE, "Invalid elevation band specification: \"%s\"", bandSpec.c_str());
                    }

                    if(bandNum > 32)
                    {
                        throw RunTimeException(CRITICAL, RTE_FAILURE, "Elevation band %d is unsupported; only bands 1..32 are supported", bandNum);
                    }

                    resolvedMask |= (1U << (bandNum - 1));
                }

                elevationBandsMask = resolvedMask;
            }
            else
            {
                mlog(WARNING, "Ignoring request elevation_bands for %s because fixed elevation mask is already set (0x%08X)", fileName.c_str(), elevationBandsMask);
            }
        }

        /*
         * Validate requested elevation bands against bands that can exist in this raster.
         */
        if(elevationBandsMask != 0)
        {
            const uint32_t validBands = (bandCount >= 32) ? 0xFFFFFFFFU : ((1U << bandCount) - 1U);
            const uint32_t invalidBands = elevationBandsMask & ~validBands;
            if(invalidBands != 0)
            {
                mlog(WARNING, "Elevation mask 0x%08X contains out-of-range band bits (valid mask 0x%08X) for %s",
                     elevationBandsMask, validBands, fileName.c_str());
            }
        }

        /* Store information about raster */
        xsize = dset->GetRasterXSize();
        ysize = dset->GetRasterYSize();

        CPLErr err = CE_None;
        if(overrideGeoTransform)
        {
            err = overrideGeoTransform(geoTransform, reinterpret_cast<const void*>(fileName.c_str()));
        }
        else
        {
            err = dset->GetGeoTransform(geoTransform);
        }

        CHECK_GDALERR(err);
        if(!GDALInvGeoTransform(geoTransform, invGeoTransform))
        {
            throw RunTimeException(CRITICAL, RTE_FAILURE, "Failed to get inverted geo transform: %s:", fileName.c_str());
        }

        /* Get raster boundry box */
        CHECK_GDALERR(err);
        bbox.lon_min = geoTransform[0];
        bbox.lon_max = geoTransform[0] + xsize * geoTransform[1];
        bbox.lat_max = geoTransform[3];
        bbox.lat_min = geoTransform[3] + ysize * geoTransform[5];

        cellSize = geoTransform[1];

        /* Check sampling radius */
        const int sr = parms->sampling_radius.value;
        if(sr < 0 || sr > 1000)
        {
            throw RunTimeException(CRITICAL, RTE_FAILURE, "Sampling radius %d out of range, must be between 0 and 1000 meters", sr);
        }

        /* Check slope_scale_length */
        const int ss = parms->slope_scale_length.value;
        if(ss < 0 || ss > 1000)
        {
            throw RunTimeException(CRITICAL, RTE_FAILURE, "Slope scale length %d out of range, must be between 0 and 1000 meters", ss);
        }

        /* Create coordinates transform for raster */
        createTransform();

        /* Calculate scale factors, pixel dx/dy in meters.
         * These are later used for computing slope aspect, zonal stats, etc. */

        const double dx = std::fabs(geoTransform[1]);
        const double dy = std::fabs(geoTransform[5]);
        double unitScale = 1.0;
        const bool haveCRS = !targetCRS.IsEmpty();
        if(haveCRS)
        {
            isGeographic = targetCRS.IsGeographic();
            if(!isGeographic) unitScale = targetCRS.GetLinearUnits();
        }
        else
        {
            /* Raster is missing coordinate system, assume geographic if dx < 0.1 */
            isGeographic = (dx < 0.1);
        }

        if(isGeographic)
        {
            degDxFactor = dx * 111320.0;  // meters per pixel at equator
            degDyMeters = dy * 111132.0;  // approx. meters per degree latitude
        }
        else
        {
            /* Projected CRS use meters per pixel */
            pixelDxMeters = dx * unitScale;
            pixelDyMeters = dy * unitScale;
        }
    }
    catch (const RunTimeException &e)
    {
        /* If there is an error opening the raster, retrieving its info, or getting its transform,
         * close the raster and rethrow an exception.
         */
        mlog(e.level(), "Error opening raster: %s", e.what());
        OGRCoordinateTransformation::DestroyCT(transf);
        transf = NULL;
        GDALClose((GDALDatasetH)dset);
        dset = NULL;
        bandMap.clear();
        throw;
    }
}

/*----------------------------------------------------------------------------
 * samplePOI
 *----------------------------------------------------------------------------*/
RasterSample* GdalRaster::samplePOI(OGRPoint* poi, int bandNum, double epochYears, double headingDeg)
{
    RasterSample* sample = NULL;

    /* Clear sample/subset error status */
    ssError = SS_NO_ERRORS;

    try
    {
        if(dset == NULL)
            open();

        GDALRasterBand* band = dset->GetRasterBand(bandNum);
        CHECKPTR(band);

        const double z = poi->getZ();

        /*
         * Transform the point into the raster's CRS as a 4D coordinate: the point's coordinate
         * epoch (decimal year) is passed as the time coordinate so that a time-dependent
         * operation (e.g. dynamic ITRF -> static NAD83(2011)) is evaluated at the epoch the point
         * was observed, not at the operation's reference epoch (2010.0 for ITRF -> NAD83(2011)).
         * HUGE_VAL (no point time) leaves the operation at its reference epoch, which is also
         * what the 3D OGRPoint::transform() did.
         */
        double x = poi->getX();
        double y = poi->getY();
        double zt = z;

        /*
         * The footprint needs the local mapping from ground meters to pixels. Two more
         * points, a known distance east or west and north or south of the point, go
         * through the same transform in the same call, so the mapping holds for any
         * raster projection and at the point itself. The steps go toward the equator
         * and toward the prime meridian, away from the poles and the antimeridian.
         */
        bool   hasJacobian = false;
        double jac[4] = {0.0, 0.0, 0.0, 0.0};
        double pix[2] = {0.0, 0.0};
        double stepEast  = FOOTPRINT_STEP_METERS;
        double stepNorth = FOOTPRINT_STEP_METERS;
        int    npts = 1;
        double xs[3] = {x, x, x};
        double ys[3] = {y, y, y};
        double zs[3] = {zt, zt, zt};
        double ts[3] = {epochYears, epochYears, epochYears};
        int    oks[3] = {0, 0, 0};
        if(parms->footprint && srcGeographic)
        {
            const double lat    = y * srcRadPerUnit;
            const double sinLat = std::sin(lat);
            const double cosLat = std::cos(lat);
            const double w      = std::sqrt(1.0 - (srcEccSquared * sinLat * sinLat));
            const double primeVertical = srcSemiMajor / w;                                  // radius of curvature, east
            const double meridional    = srcSemiMajor * (1.0 - srcEccSquared) / (w * w * w); // radius of curvature, north
            if(cosLat > 1e-9)
            {
                if(lat > 0.0) stepNorth = -FOOTPRINT_STEP_METERS;
                if(x > 0.0)   stepEast  = -FOOTPRINT_STEP_METERS;
                xs[1] = x + (stepEast / (primeVertical * cosLat) / srcRadPerUnit);
                ys[2] = y + (stepNorth / meridional / srcRadPerUnit);
                npts = 3;
            }
        }

        /* The return value covers all points. Without a footprint there is one point and the
         * check is the same as before; with a footprint only the point itself has to succeed */
        const int allOk = transf->Transform(npts, xs, ys, zs, ts, oks);
        if(!oks[0] || ((npts == 1) && !allOk))
            throw RunTimeException(CRITICAL, RTE_FAILURE, "Coordinates Transform failed for x,y,z,t (%lf, %lf, %lf, %lf)", poi->getX(), poi->getY(), poi->getZ(), epochYears);
        x = xs[0];
        y = ys[0];
        zt = zs[0];
        poi->setX(x);
        poi->setY(y);
        poi->setZ(zt);

        if((npts == 3) && oks[1] && oks[2])
        {
            /* Map units per ground meter, then pixels per ground meter through the inverse geotransform */
            const double mxe = (xs[1] - x) / stepEast;
            const double mye = (ys[1] - y) / stepEast;
            const double mxn = (xs[2] - x) / stepNorth;
            const double myn = (ys[2] - y) / stepNorth;
            jac[0] = (invGeoTransform[1] * mxe) + (invGeoTransform[2] * mye);
            jac[1] = (invGeoTransform[1] * mxn) + (invGeoTransform[2] * myn);
            jac[2] = (invGeoTransform[4] * mxe) + (invGeoTransform[5] * mye);
            jac[3] = (invGeoTransform[4] * mxn) + (invGeoTransform[5] * myn);
            pix[0] = invGeoTransform[0] + (invGeoTransform[1] * x) + (invGeoTransform[2] * y);
            pix[1] = invGeoTransform[3] + (invGeoTransform[4] * x) + (invGeoTransform[5] * y);
            hasJacobian = std::isfinite(jac[0]) && std::isfinite(jac[1]) && std::isfinite(jac[2]) && std::isfinite(jac[3]);
        }

        /*
         * Attempt to read raster only if it contains the point of interest.
         */
        if((poi->getX() >= bbox.lon_min) && (poi->getX() <= bbox.lon_max) &&
           (poi->getY() >= bbox.lat_min) && (poi->getY() <= bbox.lat_max))
        {
            const double vertical_shift = z - poi->getZ();
            sample = new RasterSample(gpsTime, fileId, vertical_shift);

            if(isDiscreteBand(bandNum))
            {
                /* Discrete bands are sampled as-is (no resampling/zonal/slope processing). */
                readPixel(poi, band, sample);
            }
            else
            {
                if(parms->sampling_algo == GRIORA_NearestNeighbour)
                    readPixel(poi, band, sample);
                else
                    resamplePixel(poi, band, sample);

                if(parms->zonal_stats)
                    computeZonalStats(poi, band, sample);

                if(parms->slope_aspect)
                    computeSlopeAspect(poi, band, sample);

                if(parms->footprint && hasJacobian)
                    computeFootprint(pix, jac, headingDeg, band, sample);
            }
        }
        else
        {
            ssError |= SS_OUT_OF_BOUNDS_ERROR;
        }
    }
    catch (const RunTimeException &e)
    {
        delete sample;
        sample = NULL;
        ssError |= SS_RUNTIME_ERROR;
//        mlog(e.level(), "Error sampling: %s", e.what());
    }

    return sample;
}


/*----------------------------------------------------------------------------
 * pointEpoch
 *----------------------------------------------------------------------------*/
double GdalRaster::pointEpoch(int64_t gps_ms)
{
    return (gps_ms > 0) ? TimeLib::gps2decimalyear(gps_ms) : HUGE_VAL;
}

/*----------------------------------------------------------------------------
 * subsetAOI
 *----------------------------------------------------------------------------*/
RasterSubset* GdalRaster::subsetAOI(OGRPolygon* poly, int bandNum)
{
    /*
     * Notes on extent format:
     * gdalwarp uses '-te xmin ymin xmax ymax'
     * gdalbuildvrt uses '-te xmin ymin xmax ymax'
     * gdal_translate uses '-projwin ulx uly lrx lry' or '-projwin xmin ymax xmax ymin'
     *
     * This function uses 'xmin ymin xmax ymax' for geo and map extent
     *                    'ulx uly lrx lry' for pixel extent
     */

    /* For debug tracing serialize all subset threads or debug messages will make no sense */
#define SUBSET_DEBUG_TRACE 0

#if SUBSET_DEBUG_TRACE
    static Mutex mutex;
    mutex.lock();
    mlog(CRITICAL, "Runing with serialized subsetAOI (very slow!!!)");
#endif

    RasterSubset* subset = NULL;

    /* Clear sample/subset error status */
    ssError = SS_NO_ERRORS;

    try
    {
        if(dset == NULL)
            open();

        OGREnvelope env;
        poly->getEnvelope(&env);
        if(SUBSET_DEBUG_TRACE) mlog(DEBUG, "geo aoi:     (%13.04lf, %13.04lf) (%13.04lf, %13.04lf)", env.MinX, env.MinY, env.MaxX, env.MaxY);

        /* Project AOI to map/raster coordinates */
        if(!transf->Transform(1, &env.MinX, &env.MinY))
            throw RunTimeException(CRITICAL, RTE_FAILURE, "Coordinates Transform failed for (%.2lf, %.2lf)", env.MinX, env.MinY);
        if(!transf->Transform(1, &env.MaxX, &env.MaxY))
            throw RunTimeException(CRITICAL, RTE_FAILURE, "Coordinates Transform failed for (%.2lf, %.2lf)", env.MaxX, env.MaxY);

        double aoi_minx = std::min(env.MinX, env.MaxX);
        double aoi_maxx = std::max(env.MinX, env.MaxX);
        double aoi_miny = std::min(env.MinY, env.MaxY);
        double aoi_maxy = std::max(env.MinY, env.MaxY);
        if(SUBSET_DEBUG_TRACE) mlog(DEBUG, "map aoi:     (%13.04lf, %13.04lf) (%13.04lf, %13.04lf)", aoi_minx, aoi_miny, aoi_maxx, aoi_maxy);

        const double raster_minx = bbox.lon_min;
        const double raster_miny = bbox.lat_min;
        const double raster_maxx = bbox.lon_max;
        const double raster_maxy = bbox.lat_max;
        if(SUBSET_DEBUG_TRACE) mlog(DEBUG, "map raster:  (%13.04lf, %13.04lf) (%13.04lf, %13.04lf)", raster_minx, raster_miny, raster_maxx, raster_maxy);

        /*
         * Check for AOI to be outside of raster bounds (no intersect at all)
         * It is possible that after projecting into map coordinates the AOI is no longer intersecting the raster.
         * This is not an error.
         */
        if(aoi_maxx < raster_minx)
            throw RunTimeException(DEBUG, RTE_STATUS, "AOI out of bounds, aoi_max < raster_minx");

        if(aoi_minx > raster_maxx)
            throw RunTimeException(DEBUG, RTE_STATUS, "AOI out of bounds, aoi_minx > raster_maxx");

        if(aoi_maxy < raster_miny)
            throw RunTimeException(DEBUG, RTE_STATUS, "AOI out of bounds, aoi_maxy < raster_miny");

        if(aoi_miny > raster_maxy)
            throw RunTimeException(DEBUG, RTE_STATUS, "AOI out of bounds, aoi_miny  > raster_maxy");

        /* AOI intersects with raster, adjust AOI if needed */
        if(aoi_minx < raster_minx)
        {
            if(SUBSET_DEBUG_TRACE) mlog(DEBUG, "Clipped aoi_minx %.04lf to raster_minx %.04lf", aoi_minx, raster_minx);
            aoi_minx = raster_minx;
        }
        if(aoi_miny < raster_miny)
        {
            if(SUBSET_DEBUG_TRACE) mlog(DEBUG, "Clipped aoi_miny %.04lf to raster_miny %.04lf", aoi_miny, raster_miny);
            aoi_miny = raster_miny;
        }
        if(aoi_maxx > raster_maxx)
        {
            if(SUBSET_DEBUG_TRACE) mlog(DEBUG, "Clipped aoi_maxx %.04lf to raster_maxx %.04lf", aoi_maxx, raster_maxx);
            aoi_maxx = raster_maxx;
        }
        if(aoi_maxy > raster_maxy)
        {
            if(SUBSET_DEBUG_TRACE) mlog(DEBUG, "Clipped aoi_maxy %.04lf to raster_maxy %.04lf", aoi_maxy, raster_maxy);
            aoi_maxy = raster_maxy;
        }

        if(SUBSET_DEBUG_TRACE) mlog(DEBUG, "map aoi:     (%13.04lf, %13.04lf) (%13.04lf, %13.04lf)", aoi_minx, aoi_miny, aoi_maxx, aoi_maxy);

        /* Get AOI pixel corners: upper left, lower right */
        int ulx;
        int uly;
        int lrx;
        int lry;
        map2pixel(aoi_minx, aoi_maxy, ulx, uly);
        map2pixel(aoi_maxx, aoi_miny, lrx, lry);
        if(SUBSET_DEBUG_TRACE) mlog(DEBUG, "pixel aoi:   (%13d, %13d) (%13d, %13d)", ulx, uly, lrx, lry);

        const uint32_t _xsize = lrx - ulx;
        const uint32_t _ysize = lry - uly;

        /* Sanity check for GCC optimizer 'bug'. Raster's top left corner pixel must be (0, 0) */
        int raster_ulx;
        int raster_uly;
        map2pixel(raster_minx, raster_maxy, raster_ulx, raster_uly);
        if(raster_ulx != 0 || raster_uly != 0)
        {
            ssError |= SS_OUT_OF_BOUNDS_ERROR;
            throw RunTimeException(CRITICAL, RTE_FAILURE, "Raster's upleft pixel (%d, %d) is not (0, 0)", raster_ulx, raster_uly);
        }

        /* Sanity check for AOI top left corner pixel, must be < raster */
        if(ulx < raster_ulx || uly < raster_uly)
        {
            ssError |= SS_OUT_OF_BOUNDS_ERROR;
            throw RunTimeException(CRITICAL, RTE_FAILURE, "AOI upleft pixel (%d, %d) < raster upleft pixel (%d, %d)", ulx, uly, raster_ulx, raster_uly);
        }

        subset = getSubset(ulx, uly, _xsize, _ysize, bandNum);
    }
    catch (const RunTimeException &e)
    {
        mlog(e.level(), "Error subsetting: %s", e.what());
    }

#if SUBSET_DEBUG_TRACE
    mutex.unlock();
#endif

    return subset;
}


/*----------------------------------------------------------------------------
 * getPixels
 *----------------------------------------------------------------------------*/
uint8_t* GdalRaster::getPixels(uint32_t ulx, uint32_t uly, uint32_t _xsize, uint32_t _ysize, int bandNum)
{
    /* Clear error status */
    ssError = SS_NO_ERRORS;

    uint8_t* data = NULL;

    try
    {
        if(dset == NULL)
            open();

        if(ulx >= xsize)
            throw RunTimeException(CRITICAL, RTE_FAILURE, "Upleft pixel's x out of bounds: %u", ulx);

        if(uly >= ysize)
            throw RunTimeException(CRITICAL, RTE_FAILURE, "Upleft pixel's y out of bounds: %u", uly);

        if(_xsize == 0)
        {
            /* Read all raster columns starting at ulx */
            _xsize = xsize - ulx;
        }

        if(_ysize == 0)
        {
            /* Read all raster rows starting at uly */
            _ysize = ysize - uly;
        }

        if(ulx + _xsize > xsize)
            throw RunTimeException(CRITICAL, RTE_FAILURE, "columns out of bounds");

        if(uly + _ysize > ysize)
            throw RunTimeException(CRITICAL, RTE_FAILURE, "rows out of bounds");

        GDALRasterBand* band = dset->GetRasterBand(bandNum);
        CHECKPTR(band);
        const GDALDataType dtype = band->GetRasterDataType();

        /* Make all uint64_t, with uint32_t got an overflow */
        const uint64_t typeSize  = GDALGetDataTypeSizeBytes(dtype);
        const uint64_t longXsize = static_cast<uint64_t>(_xsize);
        const uint64_t longYsize = static_cast<uint64_t>(_ysize);
        const uint64_t size      = longXsize * longYsize * typeSize;
        data = new uint8_t[size];
        CHECKPTR(data);

        int cnt = 1;
        OGRErr err = CE_None;
        do
        {
            GDALRasterIOExtraArg* argsPtr = NULL;
            GDALRasterIOExtraArg  args;

            if(parms->sampling_algo != GRIORA_NearestNeighbour)
            {
                INIT_RASTERIO_EXTRA_ARG(args);
                args.eResampleAlg = static_cast<GDALRIOResampleAlg>(parms->sampling_algo.value);
                argsPtr = &args;
            }
            err = band->RasterIO(GF_Read, ulx, uly, _xsize, _ysize, data, _xsize, _ysize, dtype, 0, 0, argsPtr);
        } while(err != CE_None && cnt--);

        if(err != CE_None)
        {
            ssError |= SS_READ_ERROR;
            throw RunTimeException(CRITICAL, RTE_FAILURE, "RasterIO call failed: %d", err);
        }

        mlog(DEBUG, "read %ld bytes (%.1fMB), pixel_ulx: %d, pixel_uly: %d, cols2read: %d, rows2read: %d, datatype %s\n",
             size, (float)size/(1024*1024), ulx, uly, _xsize, _ysize, GDALGetDataTypeName(dtype));
    }
    catch (const RunTimeException &e)
    {
        mlog(e.level(), "Error reading pixel: %s", e.what());
        delete [] data;
        data = NULL;
    }

    return data;
}


/*----------------------------------------------------------------------------
 * getBandNumber
 *----------------------------------------------------------------------------*/
int GdalRaster::getBandNumber(const string& bandName)
{
    if(bandName.empty())
    {
        mlog(ERROR, "Band specification is empty");
        return NO_BAND;
    }

    /* Numeric band selector (e.g. "1", "2", ...). */
    char* endPtr = NULL;
    errno = 0;
    const long bandNum = std::strtol(bandName.c_str(), &endPtr, 10);
    const bool bandNameIsNumeric = (endPtr != bandName.c_str()) && (*endPtr == '\0') && (errno == 0);

    if(bandNameIsNumeric)
    {
        if(bandNum < 1)
        {
            mlog(ERROR, "Band number \"%s\" is invalid", bandName.c_str());
            return NO_BAND;
        }

        if(dset)
        {
            const int bandCount = dset->GetRasterCount();
            if(bandNum > bandCount)
            {
                mlog(ERROR, "Band number \"%s\" out of range 1..%d", bandName.c_str(), bandCount);
                return NO_BAND;
            }
        }

        return static_cast<int>(bandNum);
    }

    /* Named band selector. */
    auto it = bandMap.find(bandName);
    if(it == bandMap.end())
    {
        mlog(ERROR, "Band \"%s\" not found", bandName.c_str());
        return NO_BAND;
    }
    return it->second;
}


/*----------------------------------------------------------------------------
 * setCRSfromWkt
 *----------------------------------------------------------------------------*/
void GdalRaster::setCRSfromWkt(OGRSpatialReference& sref, const char* wkt)
{
    // mlog(DEBUG, "%s", wkt.c_str());
    const OGRErr ogrerr = sref.importFromWkt(wkt);
    CHECK_GDALERR(ogrerr);
}


/*----------------------------------------------------------------------------
 * getUUID
 *----------------------------------------------------------------------------*/
string GdalRaster::getUUID(void)
{
    return UString().c_str();
}


/*----------------------------------------------------------------------------
 * initAwsAccess
 *----------------------------------------------------------------------------*/
void GdalRaster::initAwsAccess(const GeoFields* _parms)
{
    if(_parms->asset.asset)
    {
        /* Set AWS_REGION for sliderule bucket */
        const FString project_path("/vsis3/%s/", SystemConfig::settings().projectBucket.value.c_str());
        const char* project_region = SystemConfig::settings().projectRegion.value.c_str();
        VSISetPathSpecificOption(project_path.c_str(), "AWS_REGION", project_region);

        const char* path = _parms->asset.asset->getPath();
        const char* identity = _parms->asset.asset->getIdentity();
        const char* endpoint = _parms->asset.asset->getEndpoint();
        const CredentialStore::Credential credentials = CredentialStore::get(identity);

        /* If path is null, there is nothing to set */
        if(path == NULL) return;

        /* Set endpoint for specific path */
        if((path == StringLib::find(path, "/vsis3/")) && (endpoint && endpoint[0] != '\0'))
        {
            VSISetPathSpecificOption(path, "AWS_S3_ENDPOINT", endpoint);
            VSISetPathSpecificOption(path, "AWS_HTTPS", "YES");
        }

        if(!credentials.expiration.value.empty())
        {
            VSISetPathSpecificOption(path, "AWS_ACCESS_KEY_ID", credentials.accessKeyId.value.c_str());
            VSISetPathSpecificOption(path, "AWS_SECRET_ACCESS_KEY", credentials.secretAccessKey.value.c_str());
            VSISetPathSpecificOption(path, "AWS_SESSION_TOKEN", credentials.sessionToken.value.c_str());
        }
        else
        {
            /* same as AWS CLI option '--no-sign-request' */
            VSISetPathSpecificOption(path, "AWS_NO_SIGN_REQUEST", "YES");
        }
    }
}


/*----------------------------------------------------------------------------
 * makeRectangle
 *----------------------------------------------------------------------------*/
OGRPolygon GdalRaster::makeRectangle(double minx, double miny, double maxx, double maxy)
{
    OGRPolygon poly;
    OGRLinearRing lr;

    /* Clockwise for interior of polygon */
    lr.addPoint(minx, miny);
    lr.addPoint(minx, maxy);
    lr.addPoint(maxx, maxy);
    lr.addPoint(maxx, miny);
    lr.addPoint(minx, miny);
    poly.addRing(&lr);
    return poly;
}


/******************************************************************************
 * PRIVATE METHODS
 ******************************************************************************/

/*----------------------------------------------------------------------------
 * isElevationBand
 *----------------------------------------------------------------------------*/
bool GdalRaster::isElevationBand(int bandNum) const
{
    if((bandNum <= 0) || (bandNum > 32))
        return false;

    return (elevationBandsMask & (1U << (bandNum - 1))) != 0;
}

/*----------------------------------------------------------------------------
 * isElevationBand
 *----------------------------------------------------------------------------*/
bool GdalRaster::isElevationBand(const GDALRasterBand* band) const
{
    if(band == NULL)
        return false;

    return isElevationBand(band->GetBand());
}

/*----------------------------------------------------------------------------
 * isDiscreteBand
 *----------------------------------------------------------------------------*/
bool GdalRaster::isDiscreteBand(int bandNum) const
{
    return !isElevationBand(bandNum);
}

/*----------------------------------------------------------------------------
 * readPixel
 *----------------------------------------------------------------------------*/
void GdalRaster::readPixel(const OGRPoint* poi, GDALRasterBand* band, RasterSample* sample)
{
    /* Use fast method recomended by GDAL docs to read individual pixel */
    try
    {
        int x, y;
        map2pixel(poi, x, y);

        // mlog(DEBUG, "%dP, %dL\n", x, y);

        int xBlockSize = 0;
        int yBlockSize = 0;

        band->GetBlockSize(&xBlockSize, &yBlockSize);

        /* Raster offsets to block of interest */
        const int xblk = x / xBlockSize;
        const int yblk = y / yBlockSize;

        GDALRasterBlock* block = NULL;
        int cnt = 1;
        while(true)
        {
            /* Retry read if error */
            block = band->GetLockedBlockRef(xblk, yblk, false);
            if(block == NULL && cnt--) s3sleep();
            else break;
        }

        if(block == NULL)
        {
            ssError |= SS_READ_ERROR;
            throw RunTimeException(CRITICAL, RTE_FAILURE, "Failed to get block: %d, %d", xblk, yblk);
        }

        /* Get data block pointer, no memory copied but block is locked */
        void* data = block->GetDataRef();
        if (data == NULL)
        {
            /* Before bailing release the block... */
            block->DropLock();
            CHECKPTR(data);
        }

        /* Calculate x, y inside of block */
        const int _x = x % xBlockSize;
        const int _y = y % yBlockSize;
        const int offset = _y * xBlockSize + _x;

        /* Be carefull using offset based on the pixel data type */
        switch(band->GetRasterDataType())
        {
        case GDT_Byte:
        {
            const uint8_t* p = static_cast<uint8_t*>(data);
            sample->value = p[offset];
        }
        break;

        case GDT_Int8:
        {
            const int8_t* p = static_cast<int8_t*>(data);
            sample->value = p[offset];
        }
        break;

        case GDT_UInt16:
        {
            const uint16_t* p = static_cast<uint16_t*>(data);
            sample->value = p[offset];
        }
        break;

        case GDT_Int16:
        {
            const int16_t* p = static_cast<int16_t*>(data);
            sample->value = p[offset];
        }
        break;

        case GDT_UInt32:
        {
            const uint32_t* p = static_cast<uint32_t*>(data);
            sample->value = p[offset];
        }
        break;

        case GDT_Int32:
        {
            const int32_t* p = static_cast<int32_t*>(data);
            sample->value = p[offset];
        }
        break;

        case GDT_Int64:
        {
            const int64_t* p = static_cast<int64_t*>(data);
            sample->value = p[offset];
        }
        break;

        case GDT_UInt64:
        {
            const uint64_t* p = static_cast<uint64_t*>(data);
            sample->value = p[offset];
        }
        break;

        case GDT_Float32:
        {
            const float* p = static_cast<float*>(data);
            sample->value = p[offset];
        }
        break;

        case GDT_Float64:
        {
            const double* p = static_cast<double*>(data);
            sample->value = p[offset];
        }
        break;

        default:
            /*
             * Complex numbers are supported but not needed at this point.
             */
            block->DropLock();
            throw RunTimeException(CRITICAL, RTE_FAILURE, "Unsuported data type %d, in raster: %s:", band->GetRasterDataType(), fileName.c_str());
        }

        /* Done reading, release block lock */
        block->DropLock();
        if(nodataCheck(sample, band) && isElevationBand(band))
        {
            sample->value += sample->verticalShift;
        }

        sample->bandName = band->GetDescription();

        // mlog(DEBUG, "Value: %.2lf, x: %u, y: %u, xblk: %u, yblk: %u, bcol: %u, brow: %u, offset: %u",
        //      sample->value, x, y, xblk, yblk, _x, _y, offset);
    }
    catch (const RunTimeException &e)
    {
        ssError |= SS_READ_ERROR;
        mlog(e.level(), "Error reading from raster: %s", e.what());
        throw;
    }
}

/*----------------------------------------------------------------------------
 * resamplePixel
 *----------------------------------------------------------------------------*/
void GdalRaster::resamplePixel(const OGRPoint* poi, GDALRasterBand* band, RasterSample* sample)
{
    try
    {
        int windowSize;
        int offset;

        /* If zero radius provided, use defaul kernels for each sampling algorithm */
        if(parms->sampling_radius == 0)
        {
            int kernel = 0;

            if (parms->sampling_algo == GeoFields::BILINEAR_ALGO)
                kernel = 2; /* 2x2 kernel */
            else if (parms->sampling_algo == GeoFields::CUBIC_ALGO)
                kernel = 4; /* 4x4 kernel */
            else if (parms->sampling_algo == GeoFields::CUBICSPLINE_ALGO)
                kernel = 4; /* 4x4 kernel */
            else if (parms->sampling_algo == GeoFields::LANCZOS_ALGO)
                kernel = 6; /* 6x6 kernel */
            else if (parms->sampling_algo == GeoFields::AVERAGE_ALGO)
                kernel = 6; /* No default kernel, pick something */
            else if (parms->sampling_algo == GeoFields::MODE_ALGO)
                kernel = 6; /* No default kernel, pick something */
            else if (parms->sampling_algo == GeoFields::GAUSS_ALGO)
                kernel = 6; /* No default kernel, pick something */

            windowSize = kernel + 1;    // Odd window size around pixel
            offset = (kernel / 2);
        }
        else
        {
            const int radiusInPixels = radius2pixels(parms->sampling_radius.value, poi->getY());
            windowSize = radiusInPixels * 2 + 1;  // Odd window size around pixel
            offset = radiusInPixels;
        }

        int x, y;
        map2pixel(poi, x, y);

        const int _x = x - offset;
        const int _y = y - offset;

        GDALRasterIOExtraArg args;
        INIT_RASTERIO_EXTRA_ARG(args);
        args.eResampleAlg = static_cast<GDALRIOResampleAlg>(parms->sampling_algo.value);

        const bool validWindow = containsWindow(_x, _y, xsize, ysize, windowSize);
        if(validWindow)
        {
            readWithRetry(band, _x, _y, windowSize, windowSize, &sample->value, 1, 1, &args);
            if(nodataCheck(sample, band) && isElevationBand(band))
            {
                sample->value += sample->verticalShift;
            }
            sample->bandName = band->GetDescription();
        }
        else
        {
            /* At least return pixel value if unable to resample raster */
            readPixel(poi, band, sample);
        }
    }
    catch (const RunTimeException &e)
    {
        mlog(e.level(), "Error resampling pixel: %s", e.what());
        throw;
    }
}

/*----------------------------------------------------------------------------
 * computeZonalStats
 *----------------------------------------------------------------------------*/
void GdalRaster::computeZonalStats(const OGRPoint* poi, GDALRasterBand* band, RasterSample* sample)
{
    double *samplesArray = NULL;

    try
    {
        int x, y;
        map2pixel(poi, x, y);

        const int radiusInPixels = radius2pixels(parms->sampling_radius.value, poi->getY());
        const int windowSize = radiusInPixels * 2 + 1; // Odd window size around pixel
        const int newx = x - radiusInPixels;
        const int newy = y - radiusInPixels;

        GDALRasterIOExtraArg args;
        INIT_RASTERIO_EXTRA_ARG(args);
        args.eResampleAlg = static_cast<GDALRIOResampleAlg>(parms->sampling_algo.value);

        if(!containsWindow(newx, newy, xsize, ysize, windowSize))
            throw RunTimeException(DEBUG, RTE_FAILURE, "sampling window outside of raster bbox");

        samplesArray = new double[windowSize*windowSize];
        readWithRetry(band, newx, newy, windowSize, windowSize, samplesArray, windowSize, windowSize, &args);

        /* One of the windows (raster or index data set) was valid. Compute zonal stats */
        double min = std::numeric_limits<double>::max();
        double max = std::numeric_limits<double>::min();
        double sum = 0;

        int hasNodata = FALSE;
        const double nodata = band->GetNoDataValue(&hasNodata);
        vector<double> validSamples;
        /*
         * Only use pixels within radius from pixel containing point of interest.
         * Ignore nodata values.
         */
        const double r2 = static_cast<double>(radiusInPixels) * static_cast<double>(radiusInPixels);

        for(int _y = 0; _y < windowSize; _y++)
        {
            for(int _x = 0; _x < windowSize; _x++)
            {
                double value = samplesArray[_y*windowSize + _x];
                if(hasNodata && isNodata(value, nodata))
                    continue;

                if(isElevationBand(band))
                    value += sample->verticalShift;

                const double dxp = _x - radiusInPixels;
                const double dyp = _y - radiusInPixels;
                const double d2  = dxp*dxp + dyp*dyp;

                if (d2 <= r2)
                {
                    if(value < min) min = value;
                    if(value > max) max = value;
                    sum += value;
                    validSamples.push_back(value);
                }
            }
        }

        const int validSamplesCnt = validSamples.size();
        if(validSamplesCnt > 0)
        {
            double stdev = 0;  /* Standard deviation */
            double mad   = 0;  /* Median absolute deviation (MAD) */
            const double mean  = sum / validSamplesCnt;

            for(int i = 0; i < validSamplesCnt; i++)
            {
                const double value = validSamples[i];
                stdev += std::pow(value - mean, 2);
                mad   += std::fabs(value - mean);
            }

            stdev = std::sqrt(stdev / validSamplesCnt);
            mad   = mad / validSamplesCnt;

            /*
             * Calculate median
             * For performance use nth_element algorithm from std library since it sorts only part of the vector
             * NOTE: (vector will be reordered by nth_element)
             */
            const std::size_t n = validSamplesCnt / 2;
            std::nth_element(validSamples.begin(), validSamples.begin() + n, validSamples.end());
            double median = validSamples[n];
            if(!(validSamplesCnt & 0x1))
            {
                /* Even number of samples, calculate average of two middle samples */
                std::nth_element(validSamples.begin(), validSamples.begin() + n-1, validSamples.end());
                median = (median + validSamples[n-1]) / 2;
            }

            /* Store calculated zonal stats */
            sample->stats.count  = validSamplesCnt;
            sample->stats.min    = min;
            sample->stats.max    = max;
            sample->stats.mean   = mean;
            sample->stats.median = median;
            sample->stats.stdev  = stdev;
            sample->stats.mad    = mad;
        }
    }
    catch(const RunTimeException& e)
    {
        mlog(e.level(), "Error computing zonal stats: %s", e.what());
        /* Don't rethrow, pixel may have been sampled successfully but zonal stats calculation failed */
    }

    delete[] samplesArray;
}

/*----------------------------------------------------------------------------
 * computeSlopeAspect
 *
 *  – Returns slope in degrees [0…90] and aspect in degrees CW from north
 *    (compass azimuth of the downslope direction) in [0…360); aspect is NaN
 *    if the cell is perfectly flat or if slope is undefined.
 *----------------------------------------------------------------------------*/
void GdalRaster::computeSlopeAspect(const OGRPoint* poi, GDALRasterBand* band, RasterSample* sample)
{
    try
    {
        /* Convert geographic to pixel coordinates */
        int x, y;
        map2pixel(poi, x, y);

        double dx, dy;
        if(isGeographic)
        {
            const double lat = poi->getY();                       // degrees
            dx = degDxFactor * std::cos(lat * M_PI / 180.0);      // meters per pixel (lon)
            dy = degDyMeters;                                     // meters per pixel (lat)
        }
        else
        {
            dx = pixelDxMeters;
            dy = pixelDyMeters;
        }

        /* Desired length-scale in metres (0 → native roughness) */
        const double L = parms->slope_scale_length.value;

        /* Kernel half-width: kHalf = 1 ⇒ 3×3 */
        const int kHalf = (L <= dx || L <= 0.0) ? 1 : std::max(1, static_cast<int>(std::round(L / dx / 2.0)));

        /* Kernel size in pixels */
        const int windowSize = 2 * kHalf + 1;

        /* Init outputs to NaN */
        sample->derivs.count     = 0;
        sample->derivs.slopeDeg  = std::numeric_limits<double>::quiet_NaN();
        sample->derivs.aspectDeg = std::numeric_limits<double>::quiet_NaN();

        /* Guard window inside raster */
        if (!containsWindow(x - kHalf, y - kHalf, xsize, ysize, windowSize))
            throw RunTimeException(DEBUG, RTE_FAILURE, "sampling window outside of raster bbox");

        /* Read window */
        vector<double> buf(windowSize * windowSize);
        GDALRasterIOExtraArg args;
        INIT_RASTERIO_EXTRA_ARG(args);
        args.eResampleAlg = static_cast<GDALRIOResampleAlg>(parms->sampling_algo.value);

        readWithRetry(band,
                      x - kHalf, y - kHalf,
                      windowSize, windowSize,
                      buf.data(), windowSize, windowSize, &args);

        /* Vertical shift if this band is the DEM */
        if (isElevationBand(band))
        {
            for (double& v : buf)
                v += sample->verticalShift;
        }

        /* Generalised Horn derivatives */
        auto idx = [&](int r, int c){ return r * windowSize + c; };

        double dzdx = 0.0, dzdy = 0.0;
        double wsum_dx = 0.0, wsum_dy = 0.0;     // track how much weight is valid

        int hasNodata = FALSE;
        const double nodata = band->GetNoDataValue(&hasNodata);
        uint32_t validSamplesCnt = 0;

        for (int r = -kHalf; r <= kHalf; ++r)
        {
            for (int c = -kHalf; c <= kHalf; ++c)
            {
                const double val = buf[idx(r + kHalf, c + kHalf)];
                if(hasNodata && isNodata(val, nodata))
                    continue;

                validSamplesCnt++;

                /* Skip center pixel */
                if (r == 0 && c == 0) continue;

                const double w = (r == 0 || c == 0) ? 2.0 : 1.0;   // Horn edge/corner
                dzdx     += w * val * c;
                dzdy     += w * val * r;
                wsum_dx  += w * c * c;          // least squares normalization, sum(w*c^2)
                wsum_dy  += w * r * r;
            }
        }

        /* Abort if we lost all weight in one direction */
        if (wsum_dx == 0.0 || wsum_dy == 0.0)
            throw RunTimeException(DEBUG, RTE_FAILURE, "Cannot compute slope/aspect, too many no-data pixels");

        dzdx /= (wsum_dx * dx);
        dzdy /= (wsum_dy * dy);

        /* Slope & aspect */
        constexpr double RAD2DEG = 180.0 / M_PI;
        const double slopeRad = std::atan(std::hypot(dzdx, dzdy));
        const double slopeDeg = slopeRad * RAD2DEG;

        double aspectDeg;
        if (slopeRad == 0.0)
        {
            /* Flat cell, downslope direction is undefined (gdaldem returns nodata here) */
            aspectDeg = std::numeric_limits<double>::quiet_NaN();
        }
        else
        {
            /* Trigonometric angle of the downslope direction, CCW from east */
            double aRad = std::atan2(dzdy, -dzdx);
            if(aRad < 0) aRad += 2 * M_PI;
            const double trigDeg = aRad * RAD2DEG;

            /* Convert to compass azimuth, CW from north, in [0, 360): the same final
             * step gdaldem applies unless -trigonometric is requested; fmod keeps the
             * result in range without an exact-equality check on a double. */
            aspectDeg = std::fmod(450.0 - trigDeg, 360.0);
        }

        /* Store */
        sample->derivs.count     = validSamplesCnt;
        sample->derivs.slopeDeg  = slopeDeg;
        sample->derivs.aspectDeg = aspectDeg;
    }
    catch (const RunTimeException& e)
    {
        mlog(e.level(), "Error computing slope/aspect: %s", e.what());
        /* Don't rethrow, pixel may have been sampled successfully but zonal stats calculation failed */
    }
}


/*----------------------------------------------------------------------------
 * Footprint helpers
 *
 *  Exact overlap areas between raster pixels and a footprint, in pixel
 *  coordinates. A rectangle on the ground is a parallelogram in pixel space and
 *  an ellipse stays an ellipse, so both are described by the pixel-space images
 *  a and b of their two half axes.
 *----------------------------------------------------------------------------*/
namespace
{
    struct FpPoint
    {
        double x;
        double y;
    };

    double fpCross(const FpPoint& a, const FpPoint& b) { return (a.x * b.y) - (a.y * b.x); }
    double fpDot  (const FpPoint& a, const FpPoint& b) { return (a.x * b.x) + (a.y * b.y); }

    /* Sutherland-Hodgman clip of a convex polygon by the half plane a*x + b*y + c >= 0; returns the vertex count */
    int fpClip(const FpPoint* in, int n, FpPoint* out, double a, double b, double c)
    {
        int m = 0;
        if(n == 0) return 0;
        FpPoint s = in[n - 1];
        double ds = (a * s.x) + (b * s.y) + c;
        for(int i = 0; i < n; i++)
        {
            const FpPoint e = in[i];
            const double de = (a * e.x) + (b * e.y) + c;
            if(de >= 0)
            {
                if(ds < 0)
                {
                    const double t = ds / (ds - de);
                    out[m++] = {s.x + (t * (e.x - s.x)), s.y + (t * (e.y - s.y))};
                }
                out[m++] = e;
            }
            else if(ds >= 0)
            {
                const double t = ds / (ds - de);
                out[m++] = {s.x + (t * (e.x - s.x)), s.y + (t * (e.y - s.y))};
            }
            s = e;
            ds = de;
        }
        return m;
    }

    /* Shoelace area of a polygon */
    double fpArea(const FpPoint* p, int n)
    {
        double area = 0.0;
        for(int i = 0; i < n; i++) area += fpCross(p[i], p[(i + 1) % n]);
        return 0.5 * std::fabs(area);
    }

    /* Extent [xl, xr] of a convex quadrilateral along the horizontal line at y; false if the line misses it */
    bool fpChord(const FpPoint* q, double y, double& xl, double& xr)
    {
        xl = std::numeric_limits<double>::max();
        xr = std::numeric_limits<double>::lowest();
        int hits = 0;
        for(int k = 0; k < 4; k++)
        {
            const FpPoint p0 = q[k];
            const FpPoint p1 = q[(k + 1) & 3];
            if((p0.y <= y && p1.y > y) || (p1.y <= y && p0.y > y))
            {
                const double x = p0.x + ((y - p0.y) / (p1.y - p0.y) * (p1.x - p0.x));
                xl = std::min(xl, x);
                xr = std::max(xr, x);
                hits++;
            }
        }
        return hits >= 2;
    }

    /* Signed area of the unit circle intersected with the triangle (origin, a, b) */
    double fpCircleTriangle(const FpPoint& a, const FpPoint& b)
    {
        auto sector = [](const FpPoint& u, const FpPoint& v) { return 0.5 * std::atan2(fpCross(u, v), fpDot(u, v)); };

        const double da2 = fpDot(a, a);
        const double db2 = fpDot(b, b);
        if(da2 <= 1.0 && db2 <= 1.0) return 0.5 * fpCross(a, b);

        /* Crossings of the segment a + t*(b - a) with the circle */
        const FpPoint d = {b.x - a.x, b.y - a.y};
        const double qa = fpDot(d, d);
        const double qb = 2.0 * fpDot(a, d);
        const double qc = da2 - 1.0;
        const double disc = (qb * qb) - (4.0 * qa * qc);
        if(disc <= 0.0 || qa == 0.0) return sector(a, b);

        const double sq = std::sqrt(disc);
        const double t1 = (-qb - sq) / (2.0 * qa);
        const double t2 = (-qb + sq) / (2.0 * qa);
        auto at = [&](double t) { return FpPoint{a.x + (t * d.x), a.y + (t * d.y)}; };

        if(da2 <= 1.0)                      // a inside, b outside
        {
            const FpPoint p = at(t2);
            return (0.5 * fpCross(a, p)) + sector(p, b);
        }
        if(db2 <= 1.0)                      // a outside, b inside
        {
            const FpPoint p = at(t1);
            return sector(a, p) + (0.5 * fpCross(p, b));
        }
        if(t1 >= 1.0 || t2 <= 0.0) return sector(a, b);    // both outside, no crossing within the segment

        const FpPoint p1 = at(t1);
        const FpPoint p2 = at(t2);
        return sector(a, p1) + (0.5 * fpCross(p1, p2)) + sector(p2, b);
    }

    /* Validity test for the pixels of a window: a pixel is left out when it is not finite
     * or equals the nodata value of the band; the tolerance is worked out once per window */
    struct FpNodata
    {
        bool   test = false;    /* finite nodata value to compare against */
        double nd   = 0.0;
        double eps  = 0.0;

        FpNodata(int hasNodata, double nodata)
        {
            /* a NaN or infinite nodata value needs no comparison: such pixels are not finite */
            test = hasNodata && std::isfinite(nodata);
            nd   = nodata;
            eps  = test ? std::max(1e-11, std::fabs(nodata) * 1e-6) : 0.0;
        }

        bool invalid(double v) const
        {
            return !std::isfinite(v) || (test && std::fabs(v - nd) <= eps);
        }
    };

    /* Weighted sums over the valid pixels of the window that was read */
    struct FpWindow
    {
        const double*       buf;
        int                 x0;     /* window origin and size, in the footprint's local pixel frame */
        int                 y0;
        int                 nx;
        int                 ny;
        const FpNodata& nodata;
        double              swz = 0.0;
        double              sw  = 0.0;

        /* caller keeps (i, j) inside the window */
        void add(int i, int j, double w)
        {
            const double v = buf[(static_cast<size_t>(j - y0) * nx) + (i - x0)];
            if(nodata.invalid(v)) return;
            swz += w * v;
            sw  += w;
        }
    };

    /*
     * Parallelogram with corners q: each pixel row is a strip. The pixels between the
     * chords along the top and bottom of the strip lie wholly inside (the shape is
     * convex), so only the pixels at the two ends of a row are clipped.
     */
    void fpRectangleWeights(const FpPoint* q, FpWindow& win)
    {
        double ymin = q[0].y;
        double ymax = q[0].y;
        for(int k = 1; k < 4; k++)
        {
            ymin = std::min(ymin, q[k].y);
            ymax = std::max(ymax, q[k].y);
        }
        const int j0 = std::max(static_cast<int>(std::floor(ymin)), win.y0);
        const int j1 = std::min(static_cast<int>(std::ceil(ymax)) - 1, win.y0 + win.ny - 1);
        const int imin = win.x0;
        const int imax = win.x0 + win.nx - 1;

        double xlp;
        double xrp;
        bool okp = fpChord(q, j0, xlp, xrp);
        for(int j = j0; j <= j1; j++)
        {
            double xln;
            double xrn;
            const bool okn = fpChord(q, j + 1.0, xln, xrn);

            /* The part of the shape inside this row */
            FpPoint s1[8];
            FpPoint s2[8];
            int n = fpClip(q, 4, s1, 0.0, 1.0, -static_cast<double>(j));
            n = fpClip(s1, n, s2, 0.0, -1.0, j + 1.0);
            if(n >= 3)
            {
                double x0 = s2[0].x;
                double x1 = s2[0].x;
                for(int k = 1; k < n; k++)
                {
                    x0 = std::min(x0, s2[k].x);
                    x1 = std::max(x1, s2[k].x);
                }
                const int ia = std::max(static_cast<int>(std::floor(x0)), imin);
                const int ib = std::min(static_cast<int>(std::ceil(x1)) - 1, imax);

                /* Columns wholly inside: [fa, fb], empty unless both chords exist */
                int fa = 1;
                int fb = 0;
                if(okp && okn)
                {
                    fa = static_cast<int>(std::ceil(std::max(xlp, xln)));
                    fb = static_cast<int>(std::floor(std::min(xrp, xrn))) - 1;
                }

                for(int i = ia; i <= ib; i++)
                {
                    if(i >= fa && i <= fb)
                    {
                        win.add(i, j, 1.0);
                        continue;
                    }
                    FpPoint t1[10];
                    FpPoint t2[10];
                    int m = fpClip(s2, n, t1, 1.0, 0.0, -static_cast<double>(i));
                    m = fpClip(t1, m, t2, -1.0, 0.0, i + 1.0);
                    if(m < 3) continue;
                    const double w = fpArea(t2, m);
                    if(w > 0.0) win.add(i, j, w);
                }
            }
            xlp = xln;
            xrp = xrn;
            okp = okn;
        }
    }

    /*
     * Ellipse centered on c: mat maps a pixel offset from c into the frame where the
     * ellipse is the unit circle, and one pixel has area detMat there. A pixel is a
     * parallelogram in that frame, and its overlap with the circle has a closed form.
     */
    void fpEllipseWeights(const FpPoint& c, const double mat[4], double detMat, double hx, double hy, FpWindow& win)
    {
        const int i0 = std::max(static_cast<int>(std::floor(c.x - hx)), win.x0);
        const int i1 = std::min(static_cast<int>(std::ceil(c.x + hx)) - 1, win.x0 + win.nx - 1);
        const int j0 = std::max(static_cast<int>(std::floor(c.y - hy)), win.y0);
        const int j1 = std::min(static_cast<int>(std::ceil(c.y + hy)) - 1, win.y0 + win.ny - 1);

        auto unit = [&](double x, double y)
        {
            const double dx = x - c.x;
            const double dy = y - c.y;
            return FpPoint{(mat[0] * dx) + (mat[1] * dy), (mat[2] * dx) + (mat[3] * dy)};
        };

        /* Half diagonal of a pixel in the unit circle frame */
        const double halfDiag = 0.5 * std::max(std::hypot(mat[0] + mat[1], mat[2] + mat[3]),
                                               std::hypot(mat[0] - mat[1], mat[2] - mat[3]));

        for(int j = j0; j <= j1; j++)
        {
            for(int i = i0; i <= i1; i++)
            {
                const FpPoint uc = unit(i + 0.5, j + 0.5);
                const double rc = std::sqrt(fpDot(uc, uc));
                if(rc >= 1.0 + halfDiag) continue;      // wholly outside

                double w = 1.0;
                if(rc > 1.0 - halfDiag)                 // may straddle the boundary
                {
                    const FpPoint k[4] = {unit(i, j), unit(i + 1.0, j), unit(i + 1.0, j + 1.0), unit(i, j + 1.0)};
                    double area = 0.0;
                    for(int e = 0; e < 4; e++) area += fpCircleTriangle(k[e], k[(e + 1) & 3]);
                    w = std::fabs(area) / detMat;
                    if(w <= 0.0) continue;
                }
                win.add(i, j, w);
            }
        }
    }
}

/*----------------------------------------------------------------------------
 * computeFootprint
 *
 *  Area-weighted mean of the band over a footprint centered on the point.
 *    pix        - the point in continuous pixel coordinates (column, row)
 *    jac        - 2x2 matrix, row major, from ground meters (east, north) at the
 *                 point to pixels (column, row)
 *    headingDeg - direction of the footprint length, degrees east of true north;
 *                 not needed for a disc
 *  The footprint size is in meters on the ground, so it does not depend on the
 *  raster's resolution, projection or orientation. Pixels outside the raster and
 *  nodata pixels count against the coverage.
 *----------------------------------------------------------------------------*/
void GdalRaster::computeFootprint(const double pix[2], const double jac[4], double headingDeg, GDALRasterBand* band, RasterSample* sample)
{
    try
    {
        sample->footprint.value    = std::numeric_limits<double>::quiet_NaN();
        sample->footprint.coverage = 0.0;

        const double length  = parms->footprint_length.value;
        const double width   = parms->footprint_width.value;
        const bool   ellipse = parms->footprint_shape.value == GeoFields::FOOTPRINT_ELLIPSE;
        if(!(length > 0.0) || !(width > 0.0))
            throw RunTimeException(DEBUG, RTE_FAILURE, "footprint length and width must be greater than zero");

        /* A disc has no orientation; every other footprint needs the heading */
        double heading = headingDeg;
        if(!std::isfinite(heading))
        {
            if(ellipse && (length == width)) heading = 0.0;
            else throw RunTimeException(DEBUG, RTE_FAILURE, "footprint needs a heading");
        }

        /* Unit vectors along and across the heading, as (east, north) */
        const double hrad = heading * M_PI / 180.0;
        const double ue = std::sin(hrad);
        const double un = std::cos(hrad);
        const double ve = un;
        const double vn = -ue;

        /* Work in a pixel frame with its origin near the point, to keep the arithmetic well conditioned */
        const double ox = std::floor(pix[0]);
        const double oy = std::floor(pix[1]);
        const FpPoint c = {pix[0] - ox, pix[1] - oy};

        /* Pixel-space images of the half length and half width */
        const FpPoint a = {((jac[0] * ue) + (jac[1] * un)) * 0.5 * length, ((jac[2] * ue) + (jac[3] * un)) * 0.5 * length};
        const FpPoint b = {((jac[0] * ve) + (jac[1] * vn)) * 0.5 * width,  ((jac[2] * ve) + (jac[3] * vn)) * 0.5 * width};
        const double det = fpCross(a, b);
        if(!std::isfinite(det) || det == 0.0)
            throw RunTimeException(DEBUG, RTE_FAILURE, "footprint is degenerate in pixel space");

        /* Bounding box of the footprint and its total area, in pixels */
        const double hx = ellipse ? std::hypot(a.x, b.x) : (std::fabs(a.x) + std::fabs(b.x));
        const double hy = ellipse ? std::hypot(a.y, b.y) : (std::fabs(a.y) + std::fabs(b.y));
        const double total = (ellipse ? M_PI : 4.0) * std::fabs(det);

        /* Window to read: the bounding box clipped to the raster, in the local frame */
        const double rx0 = -ox;                                 // raster column 0
        const double ry0 = -oy;
        const double wx0 = std::max(std::floor(c.x - hx), rx0);
        const double wy0 = std::max(std::floor(c.y - hy), ry0);
        const double wx1 = std::min(std::ceil(c.x + hx), rx0 + static_cast<double>(xsize));    // exclusive
        const double wy1 = std::min(std::ceil(c.y + hy), ry0 + static_cast<double>(ysize));
        if(!(wx1 > wx0) || !(wy1 > wy0))
            return;     // the footprint does not touch the raster: coverage stays zero

        const double npix = (wx1 - wx0) * (wy1 - wy0);
        if(npix > FOOTPRINT_MAX_PIXELS)
            throw RunTimeException(DEBUG, RTE_FAILURE, "footprint covers too many pixels: %.0lf", npix);

        const int nx = static_cast<int>(wx1 - wx0);
        const int ny = static_cast<int>(wy1 - wy0);
        vector<double> buf(static_cast<size_t>(nx) * ny);
        GDALRasterIOExtraArg args;
        INIT_RASTERIO_EXTRA_ARG(args);
        readWithRetry(band, static_cast<int>(wx0 + ox), static_cast<int>(wy0 + oy), nx, ny, buf.data(), nx, ny, &args);

        int hasNodata = FALSE;
        const double nodata = band->GetNoDataValue(&hasNodata);
        const FpNodata nodataTest(hasNodata, nodata);
        FpWindow win = {buf.data(), static_cast<int>(wx0), static_cast<int>(wy0), nx, ny, nodataTest};

        if(ellipse)
        {
            /* Inverse of [a b]: pixel offset -> unit circle frame */
            const double mat[4] = {b.y / det, -b.x / det, -a.y / det, a.x / det};
            fpEllipseWeights(c, mat, 1.0 / std::fabs(det), hx, hy, win);
        }
        else
        {
            const FpPoint q[4] = {{c.x - a.x - b.x, c.y - a.y - b.y},
                                  {c.x + a.x - b.x, c.y + a.y - b.y},
                                  {c.x + a.x + b.x, c.y + a.y + b.y},
                                  {c.x - a.x + b.x, c.y - a.y + b.y}};
            fpRectangleWeights(q, win);
        }

        /* Valid fraction of the whole footprint, including any part outside the raster */
        const double coverage = std::min(1.0, win.sw / total);
        sample->footprint.coverage = coverage;

        /* The tolerance keeps a full footprint from failing a minimum coverage of one by rounding */
        if((win.sw > 0.0) && ((coverage + 1e-9) >= parms->footprint_min_coverage.value))
        {
            /* Vertical shift if this band is the DEM, applied after the nodata test above */
            const double vshift = isElevationBand(band) ? sample->verticalShift : 0.0;
            sample->footprint.value = (win.swz / win.sw) + vshift;
        }
    }
    catch (const RunTimeException& e)
    {
        mlog(e.level(), "Error computing footprint: %s", e.what());
        /* Don't rethrow, pixel may have been sampled successfully but the footprint calculation failed */
    }
}


/*----------------------------------------------------------------------------
 * nodataCheck – GDAL‑style mutating test
 *   Returns true  ⇢  sample->value is valid
 *   Returns false ⇢  sample->value is nodata (rewrites it to NaN)
 *----------------------------------------------------------------------------*/
bool GdalRaster::nodataCheck(RasterSample* sample, GDALRasterBand* band)
{
    int hasNodata = FALSE;
    const double nd = band->GetNoDataValue(&hasNodata);

    /* No nodata defined → everything is valid */
    if(!hasNodata)
        return true;

    double& v = sample->value;

    /* NaN-as-nodata */
    if (std::isnan(nd))
        return !std::isnan(v);

    const double eps = std::max(1e-11, std::fabs(nd) * 1e-6);
    if (std::fabs(v - nd) <= eps)
    {
        /* Replace sample's nodata value with NaN */
        v = std::numeric_limits<double>::quiet_NaN();
        return false;
    }

    return true;
}

/*----------------------------------------------------------------------------
 * isNodata   –  GDAL‑style nodata test
 *   Returns true  ⇢  value should be treated as nodata
 *   Returns false ⇢  value is valid data
 *----------------------------------------------------------------------------*/
bool GdalRaster::isNodata(const double& v, const double& nd)
{
    /* NaN-as-nodata */
    if (std::isnan(nd))
        return !std::isnan(v);

    const double eps = std::max(1e-11, std::fabs(nd) * 1e-6);
    return std::fabs(v - nd) <= eps;
}

/*----------------------------------------------------------------------------
 * createTransform
 *----------------------------------------------------------------------------*/
void GdalRaster::createTransform(void)
{
    const char* crs = !robj->getCRS().empty() ? robj->getCRS().c_str() : "EPSG:7912";

    /* SetFromUserInput handles "EPSG:####", WKT1/2, PROJ strings, PROJJSON, etc. */
    OGRErr ogrerr = sourceCRS.SetFromUserInput(crs);
    if(ogrerr != OGRERR_NONE)
    {
        throw RunTimeException(CRITICAL, RTE_FAILURE, "Failed to parse source CRS: %s", crs);
    }

    const char* projref = dset->GetProjectionRef();

    /* Use projref from raster if specified and not an empty string */
    if(projref && StringLib::size(projref) > 0)
    {
        ogrerr = targetCRS.importFromWkt(projref);
        if(ogrerr != OGRERR_NONE)
            throw RunTimeException(CRITICAL, RTE_FAILURE, "Failed to parse target CRS: %s", parms->target_crs.value.c_str());
    }

    /* If caller specified overrideCRS callback, use it to get target CRS */
    if(overrideCRS)
    {
        ogrerr = overrideCRS(targetCRS, reinterpret_cast<const void*>(fileName.c_str()));
        if(ogrerr != OGRERR_NONE)
            throw RunTimeException(CRITICAL, RTE_FAILURE, "Failed to override target CRS: %s", fileName.c_str());
    }

    /* If target CRS is specified in parameters, use it to override raster's CRS or callback override */
    if(!parms->target_crs.value.empty())
    {
        targetCRS.Clear();
        ogrerr = targetCRS.SetFromUserInput(parms->target_crs.value.c_str());
        if(ogrerr != OGRERR_NONE)
            throw RunTimeException(CRITICAL, RTE_FAILURE, "Failed to parse target CRS: %s", parms->target_crs.value.c_str());
    }

    OGRCoordinateTransformationOptions options;
    if(!parms->proj_pipeline.value.empty())
    {
        /* User specified proj pipeline */
        if(!options.SetCoordinateOperation(parms->proj_pipeline.value.c_str(), false))
            throw RunTimeException(CRITICAL, RTE_FAILURE, "Failed to set user projlib pipeline");
        mlog(DEBUG, "Set projlib  pipeline: %s", parms->proj_pipeline.value.c_str());
    }
    else
    {
        /* Limit to area of interest if AOI was set, help projlib to pick right transformation and best grid shift files if needed */
        const bbox_t* aoi = &aoi_bbox; // check override first
        bool useaoi = !((aoi->lon_min == aoi->lon_max) || (aoi->lat_min == aoi->lat_max));
        if(!useaoi)
        {
            aoi = &parms->aoi_bbox.value; // check parameters
            useaoi = !((aoi->lon_min == aoi->lon_max) || (aoi->lat_min == aoi->lat_max));
        }
        if(useaoi)
        {
            if(!options.SetAreaOfInterest(aoi->lon_min, aoi->lat_min, aoi->lon_max, aoi->lat_max))
                throw RunTimeException(CRITICAL, RTE_FAILURE, "Failed to set AOI");

            mlog(DEBUG, "Limited projlib extent: (%.2lf, %.2lf) (%.2lf, %.2lf)", aoi->lon_min, aoi->lat_min, aoi->lon_max, aoi->lat_max);
        }
    }

    /* Force traditional axis order (lon, lat) */
    targetCRS.SetAxisMappingStrategy(OAMS_TRADITIONAL_GIS_ORDER);
    sourceCRS.SetAxisMappingStrategy(OAMS_TRADITIONAL_GIS_ORDER);

    transf = OGRCreateCoordinateTransformation(&sourceCRS, &targetCRS, options);
    if(transf == NULL)
        throw RunTimeException(CRITICAL, RTE_FAILURE, "Failed to create coordinates transform");

    /* Source ellipsoid, used by the footprint to step a known ground distance from a point */
    srcGeographic = false;
    if(sourceCRS.IsGeographic())
    {
        OGRErr errSemiMajor = OGRERR_NONE;
        OGRErr errInvFlattening = OGRERR_NONE;
        const double semiMajor = sourceCRS.GetSemiMajor(&errSemiMajor);
        const double invFlattening = sourceCRS.GetInvFlattening(&errInvFlattening);
        const double radPerUnit = sourceCRS.GetAngularUnits(static_cast<const char**>(NULL));
        if((errSemiMajor == OGRERR_NONE) && (errInvFlattening == OGRERR_NONE) && (semiMajor > 0.0) && (radPerUnit > 0.0))
        {
            const double f = (invFlattening > 0.0) ? (1.0 / invFlattening) : 0.0;   // a sphere reports zero
            srcSemiMajor  = semiMajor;
            srcEccSquared = f * (2.0 - f);
            srcRadPerUnit = radPerUnit;
            srcGeographic = true;
        }
    }
}

/*----------------------------------------------------------------------------
 * radius2pixels
 *----------------------------------------------------------------------------*/
int GdalRaster::radius2pixels(int radiusMeters, double lat) const
{
    if (radiusMeters <= 0) return 0;

    double dx, dy;
    if(isGeographic)
    {
        dx = degDxFactor * std::cos(lat * M_PI / 180.0);      // meters per pixel (lon)
        dy = degDyMeters;                                     // meters per pixel (lat)
    }
    else
    {
        dx = pixelDxMeters;
        dy = pixelDyMeters;
    }

    /* In case pixel's x and y dimensions are different use the largest one */
    const double pixelSize =  std::max(dx, dy);
    const int r = static_cast<int>(std::ceil(radiusMeters / pixelSize));
    return r == 0 ? 1 : r;
}

/*----------------------------------------------------------------------------
 * containsWindow
 *----------------------------------------------------------------------------*/
bool GdalRaster::containsWindow(int x, int y, int maxx, int maxy, int windowSize)
{
    if(x < 0 || y < 0)
        return false;

    if((x + windowSize >= maxx) || (y + windowSize >= maxy))
        return false;

    return true;
}

/*----------------------------------------------------------------------------
 * readWithRetry
 *----------------------------------------------------------------------------*/
void GdalRaster::readWithRetry(GDALRasterBand* band, int x, int y, int _xsize, int _ysize, void *data, int dataXsize, int dataYsize, GDALRasterIOExtraArg *args)
{
    /*
     * On AWS reading from S3 buckets may result in failed reads due to network issues/timeouts.
     * There is no way to detect this condition based on the error code returned.
     * Because of it, always retry failed read.
     */
    int cnt = 1;
    CPLErr err = CE_None;
    while(true)
    {
        /* Retry read if error */
        err = band->RasterIO(GF_Read, x, y, _xsize, _ysize, data, dataXsize, dataYsize, GDT_Float64, 0, 0, args);
        if(err != CE_None && cnt--) s3sleep();
        else break;
    }

    if (err != CE_None)
    {
        ssError |= SS_READ_ERROR;
        throw RunTimeException(CRITICAL, RTE_FAILURE, "RasterIO call failed: %d", err);
    }
}


/*----------------------------------------------------------------------------
 * getSubset
 *----------------------------------------------------------------------------*/
RasterSubset* GdalRaster::getSubset(uint32_t ulx, uint32_t uly, uint32_t _xsize, uint32_t _ysize, int bandNum)
{
    RasterSubset* subset = NULL;
    char** options = NULL;
    GDALDataset* subDset = NULL;

    try
    {
        string vsiName = "/vsimem/" + GdalRaster::getUUID() + fileName;

        /* If parentPath is a vrt rename it to .tif */
        if (vsiName.substr(vsiName.length() - 4) == ".vrt")
        {
            vsiName.erase(vsiName.length() - 4);
            vsiName += "_vrt.tif";

        }

        GDALRasterBand* band = dset->GetRasterBand(bandNum);
        CHECKPTR(band);
        const GDALDataType dtype = band->GetRasterDataType();

        /* Calculate size of subset */
        const uint64_t cols = _xsize;
        const uint64_t rows = _ysize;
        const uint64_t dataSize = GDALGetDataTypeSizeBytes(dtype);
        const uint64_t size = cols * rows * dataSize;

        subset = new RasterSubset(size, vsiName);
        const uint8_t* data = subset->getData();
        if(data)
        {
            void* _data = const_cast<void*>(reinterpret_cast<const void*>(data));

            int cnt = 1;
            OGRErr err = CE_None;
            do
            {
                err = band->RasterIO(GF_Read, ulx, uly, _xsize, _ysize, _data, _xsize, _ysize, dtype, 0, 0, NULL);
            }
            while(err != CE_None && cnt--);

            if(err != CE_None)
            {
                ssError |= SS_READ_ERROR;
                throw RunTimeException(CRITICAL, RTE_FAILURE, "RasterIO call failed: %d", err);
            }

            mlog(DEBUG, "read %ld bytes (%.1fMB), pixel_ulx: %d, pixel_uly: %d, cols2read: %u, rows2read: %u, datatype %s",
                 subset->getSize(), (float)subset->getSize()/(1024*1024), ulx, uly, _xsize, _ysize, GDALGetDataTypeName(dtype));

            /* Create subraster */
            options = CSLSetNameValue(options, "COMPRESS", "DEFLATE");

            GDALDriver* driver = GetGDALDriverManager()->GetDriverByName("GTiff");
            CHECKPTR(driver);
            subDset = driver->Create(subset->rasterName.c_str(), _xsize, _ysize, 1, dtype, options);
            CHECKPTR(subDset);

            /* Copy data to subraster */
            GDALRasterBand* _band = subDset->GetRasterBand(1);
            err = _band->RasterIO(GF_Write, 0, 0, _xsize, _ysize, _data, _xsize, _ysize, dtype, 0, 0);
            if(err != CE_None)
            {
                ssError |= SS_WRITE_ERROR;
                throw RunTimeException(CRITICAL, RTE_FAILURE, "RasterIO call failed: %d", err);
            }

            mlog(DEBUG, "Created new subraster %s", subset->rasterName.c_str());

            /* Release data after copying into subraster */
            subset->releaseData();

            /* Set geotransform */
            double newGeoTransform[6];
            newGeoTransform[0] = geoTransform[0] + ulx * geoTransform[1];
            newGeoTransform[1] = geoTransform[1];
            newGeoTransform[2] = geoTransform[2];
            newGeoTransform[3] = geoTransform[3] + uly * geoTransform[5];
            newGeoTransform[4] = geoTransform[4];
            newGeoTransform[5] = geoTransform[5];
            err = subDset->SetGeoTransform(newGeoTransform);
            if(err != CE_None)
            {
                ssError |= SS_SUBRASTER_ERROR;
                throw RunTimeException(CRITICAL, RTE_FAILURE, "Failed to set geotransform: %d", err);
            }

            /* Set projection */
            const char* projref = dset->GetProjectionRef();
            CHECKPTR(projref);
            err = subDset->SetProjection(projref);
            if(err != CE_None)
            {
                ssError |= SS_SUBRASTER_ERROR;
                throw RunTimeException(CRITICAL, RTE_FAILURE, "Failed to set projection: %d", err);
            }

            /* Cleanup */
            GDALClose(subDset);
            CSLDestroy(options);
        }
        else
        {
            ssError |= SS_MEMPOOL_ERROR;
            mlog(ERROR, "RasterSubset requested memory: %lu MB, available: %lu MB, max: %lu MB", size / (1024*1024),
                RasterSubset::getPoolSize() / (1024*1024),
                RasterSubset::MAX_SIZE / (1024*1024));
        }
    }
    catch (const RunTimeException &e)
    {
        GDALClose(subDset);
        CSLDestroy(options);
        delete subset;
        subset = NULL;
        mlog(e.level(), "Error subsetting: %s", e.what());
    }

    return subset;
}


/*----------------------------------------------------------------------------
 * maptopixel
 *----------------------------------------------------------------------------*/
void GdalRaster::map2pixel(double mapx, double mapy, int& x, int& y)
{
    /* The extra () are needed to keep GCC from optimizing the code and generating wrong results */
    x = floor(invGeoTransform[0] + ((invGeoTransform[1] * mapx) + (invGeoTransform[2] * mapy)));
    y = floor(invGeoTransform[3] + ((invGeoTransform[4] * mapx) + (invGeoTransform[5] * mapy)));
}

/*----------------------------------------------------------------------------
 * pixel2map
 *----------------------------------------------------------------------------*/
void GdalRaster::pixel2map(int x, int y, double& mapx, double& mapy)
{
    const double _x = static_cast<double>(x) + 0.5;
    const double _y = static_cast<double>(y) + 0.5;

    mapx = (geoTransform[0] + ((geoTransform[1] * _x) + (geoTransform[2] * _y)));
    mapy = (geoTransform[3] + ((geoTransform[4] * _y) + (geoTransform[5] * _y)));
}
