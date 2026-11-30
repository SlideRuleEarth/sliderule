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

#ifndef __geo_indexed_raster__
#define __geo_indexed_raster__

/******************************************************************************
 * INCLUDES
 ******************************************************************************/

#include "GdalRaster.h"
#include "RasterObject.h"
#include "Ordering.h"
#include "GeoRtree.h"
#include <atomic>
#include <unordered_map>
#include <set>

/* GEOS C++ API is unstable, use C API */
#include <geos_c.h>


/******************************************************************************
 * GEO RASTER CLASS
 ******************************************************************************/

class GeoIndexedRaster: public RasterObject
{
    public:

        /*--------------------------------------------------------------------
         * Constants
         *--------------------------------------------------------------------*/

        static const double TOLERANCE;

        static const char* FLAGS_TAG;
        static const char* VALUE_TAG;
        static const char* DATE_TAG;

        /*--------------------------------------------------------------------
         * Typedefs
         *--------------------------------------------------------------------*/

        /* Raster Sample used by batch sampling */
        typedef struct PointSample {
            OGRPoint                       point;
            int64_t                        pointIndex;    // index to the user provided list of points to sample
            double                         epoch;         // coordinate epoch of the point (decimal year), HUGE_VAL if the point has no time
            double                         heading;       // heading of the point (degrees east of true north), NaN if not set
            vector<RasterSample*>     bandSample;    // vector of samples for each band
            vector<uint8_t>           bandSampleReturned; // multiple rasters may share the same sample,
                                                               // these flags are used to avoid returning the same sample, if set a copy of the sample is returned
            uint32_t                       ssErrors;      // sampling errors

            PointSample(const OGRPoint& _point, int64_t _pointIndex, double _epoch, double _heading);
            PointSample(const PointSample& ps);

        } point_sample_t;

        struct UniqueRaster;

        /** Raster information needed for sampling */
        typedef struct RasterInfo {
            int                     elevationBandNum;  // band number for elevation
            int                     flagsBandNum;      // band number for fmask
            string             tag;               // value, fmask, etc
            uint64_t                fileId;            // file dictionary id
            UniqueRaster*           uraster;           // Pointer to the unique raster which contains the sample for this raster

            RasterInfo(void): elevationBandNum(GdalRaster::NO_BAND), flagsBandNum(GdalRaster::NO_BAND), uraster(NULL) {}
        } raster_info_t;

        /* Group of rasters belonging to the same geojson stac catalog feature */
        typedef struct RaserGroup {
            char*                      featureId;  // stac catalog feature id
            vector<raster_info_t> infovect;   // vector of rasters belonging to the same stac catalog feature
            TimeLib::gmt_time_t        gmtDate;    // feature date (can be computed from start/end dates)
            int64_t                    gpsTime;    // feature gps time in seconds
            bool                       hasFlags;   // true if this group contains a FLAGS_TAG raster

            RaserGroup(void): featureId(NULL), gmtDate{0,0,0,0,0,0}, gpsTime(0), hasFlags(false) {}
           ~RaserGroup(void) { delete[] featureId; }
        } rasters_group_t;

        /* Raster and associated points to sample, used by batch sampling */
        typedef struct UniqueRaster {
            const raster_info_t*         rinfo;
            vector<point_sample_t>  pointSamples;                       // vector of samples for each point in this raster
            int                          flagsSampleIndex;                   // index into sampled bands for flags, -1 if unresolved
            bool                         useDenseLookup;                     // true if using dense vector lookup
            vector<point_sample_t*> pointIndexLookup;                   // direct lookup by point index
            std::unordered_map<int64_t, point_sample_t*> pointIndexMap;      // sparse lookup fallback
            explicit UniqueRaster(const raster_info_t* _rinfo): rinfo(_rinfo), flagsSampleIndex(-1), useDenseLookup(true) {}
        } unique_raster_t;

        typedef Ordering<rasters_group_t*, unsigned long> GroupOrdering;

        /* Batch reader thread info used by batch sampling code */
        typedef struct BatchReader {
            GeoIndexedRaster*   obj;
            unique_raster_t*    uraster;
            Thread*             thread;
            Cond                sync;
            std::atomic<bool>   run;
            explicit BatchReader(GeoIndexedRaster* _obj);
            ~BatchReader(void);
        } batch_reader_t;

        typedef RasterObject::range_t range_t;

        /* Point and it's asociated group list */
        typedef struct {
            OGRPoint           point;
            int64_t            pointIndex;    // index to the user provided list of points to sample
            GroupOrdering*     groupList;     // all raster groups that intersect with this point
            double             epoch;         // coordinate epoch of the point (decimal year), HUGE_VAL if the point has no time
            double             heading;       // heading of the point (degrees east of true north), NaN if not set
        } point_groups_t;

        /* Samples collector thread info used by batch sampling code */
        typedef struct SampleCollector {
            GeoIndexedRaster*                  obj;
            range_t                            pGroupsRange;  // range of point groups to process for this thread
            const vector<point_groups_t>& pointsGroups;
            vector<sample_list_t*>        slvector;      // vecotor of sample lists to be returned to the user
            uint32_t                           ssErrors;      // sampling errors
            explicit SampleCollector(GeoIndexedRaster* _obj, const vector<point_groups_t>& _pointsGroups);
        } sample_collector_t;

        /* Map of raster file id to list of points to be sampled in that raster */
        typedef std::unordered_map<uint64_t, vector<uint32_t>> raster_points_map_t;

        /* GroupsFinder thread info used by batch sampling code */
        typedef struct GroupsFinder {
            GeoIndexedRaster*                obj;
            range_t                          pointsRange;
            const vector<point_info_t>* points;
            vector<point_groups_t>      pointsGroups;
            raster_points_map_t              rasterToPointsMap;
            RasterFileDictionary             threadFileDict;
            std::unordered_map<uint64_t, uint64_t> localToGlobalFileIds; // cache for mapping thread-local file ids to global ids
            std::unordered_map<long, OGRFeature*>  featureCache;         // cache cloned features by FID to avoid repeated clones

            explicit GroupsFinder (GeoIndexedRaster* _obj, const vector<point_info_t>* _points);
        } groups_finder_t;

        /* Used by GroupsFinder */
        typedef struct RasterFinder {
            const OGRGeometry*              geo;
            const vector<OGRFeature*>* featuresList;  // features to test for intersection with geo
            vector<rasters_group_t*>   rasterGroups;  // result raster groups which intersect with geo
            RasterFileDictionary&           fileDict;
            explicit RasterFinder(const OGRGeometry* geo, const vector<OGRFeature*>* _featuresList, RasterFileDictionary& _fileDict);
        } raster_finder_t;

        /*--------------------------------------------------------------------
         * Methods
         *--------------------------------------------------------------------*/

        /* import getSamples with single point */
        using RasterObject::getSamples;

        uint32_t        getSamples            (const vector<point_info_t>& points, List<sample_list_t*>& sllist, void* param=NULL) final;

    protected:

        /*--------------------------------------------------------------------
         * Methods
         *--------------------------------------------------------------------*/

                         GeoIndexedRaster      (lua_State* L, RequestParameters* _parms, const char* key, GdalRaster::overrideGeoTransform_t gtf_cb=NULL, GdalRaster::overrideCRS_t crs_cb=NULL);
        virtual uint32_t getBatchGroupSamples  (const rasters_group_t* rgroup, List<RasterSample*>* slist, uint32_t flags, uint32_t pointIndx);
        static  uint32_t getBatchGroupFlags    (const rasters_group_t* rgroup, uint32_t pointIndx);

        virtual double   getGmtDate            (const OGRFeature* feature, const char* field,  TimeLib::gmt_time_t& gmtDate);
        bool             openGeoIndex          (const string& newFile, OGRGeometry* filter=NULL);
        virtual bool     getFeatureDate        (const OGRFeature* feature, TimeLib::gmt_time_t& gmtDate);
        virtual void     getIndexFile          (const vector<point_info_t>* points, string& file) = 0;
        virtual bool     findRasters           (raster_finder_t* finder) = 0;

        /*--------------------------------------------------------------------
         * Data
         *--------------------------------------------------------------------*/

        uint32_t         ssErrors;

    private:

        /*--------------------------------------------------------------------
         * Types
         *--------------------------------------------------------------------*/

        typedef struct PerfStats {
            double  spatialFilterTime;
            double  findRastersTime;
            double  findUniqueRastersTime;
            double  samplesTime;
            double  collectSamplesTime;

            PerfStats (void) : spatialFilterTime(0), findRastersTime(0), findUniqueRastersTime(0), samplesTime(0), collectSamplesTime(0) {}
            void clear(void) { spatialFilterTime = 0; findRastersTime = 0; findUniqueRastersTime = 0; samplesTime = 0; collectSamplesTime = 0; }
            void log  (event_level_t lvl)
            {
                mlog(lvl, "Performance Stats:");
                mlog(lvl, "spatialFilter: %12.3lf", spatialFilterTime);
                mlog(lvl, "findingRasters:%12.3lf", findRastersTime);
                mlog(lvl, "findingUnique: %12.3lf", findUniqueRastersTime);
                mlog(lvl, "sampling:      %12.3lf", samplesTime);
                mlog(lvl, "collecSamples: %12.3lf", collectSamplesTime);
            }
        } perf_stats_t;

        /*--------------------------------------------------------------------
         * Constants
         *--------------------------------------------------------------------*/

        static const int DATA_TO_SAMPLE   = 0;
        static const int DATA_SAMPLED     = 1;
        static const int NUM_SYNC_SIGNALS = 2;

        /*--------------------------------------------------------------------
         * Data
         *--------------------------------------------------------------------*/

        List<batch_reader_t*>     batchReaders;
        perf_stats_t              perfStats;
        Cond                      readerDone;         // Signals when any batch reader finishes work
        std::atomic<uint32_t>     activeReaders;      // Number of batch readers currently processing work
        GdalRaster::overrideGeoTransform_t gtfcb;
        GdalRaster::overrideCRS_t crscb;

        string               indexFile;
        GdalRaster::bbox_t        bbox;
        uint32_t                  rows;
        uint32_t                  cols;

        GeoRtree                  geoRtree;
        event_level_t             samplingLogLevel;

        /*--------------------------------------------------------------------
         * Methods
         *--------------------------------------------------------------------*/

        static int      luaDimensions       (lua_State* L);
        static int      luaBoundingBox      (lua_State* L);
        static int      luaCellSize         (lua_State* L);

        static void*    batchReaderThread   (void *param);

        static void*    groupsFinderThread  (void *param);
        static void*    samplesCollectThread(void *param);

        bool            createBatchReaderThreads  (uint32_t rasters2sample);
        bool            filterRasters       (int64_t gps_ms, GroupOrdering* groupList, RasterFileDictionary& dict);
        static OGRGeometry* getConvexHull   (const vector<point_info_t>* points);
        void            applySpatialFilter  (OGRLayer* layer, OGRGeometry* filter);

        bool            findAllGroups       (const vector<point_info_t>* points,
                                             vector<point_groups_t>& pointsGroups,
                                             raster_points_map_t& rasterToPointsMap);

        bool            findUniqueRasters   (vector<unique_raster_t*>& uniqueRasters,
                                             const vector<point_groups_t>& pointsGroups,
                                             raster_points_map_t& rasterToPointsMap);

        bool            sampleUniqueRasters (const vector<unique_raster_t*>& uniqueRasters);

        bool            collectSamples      (const vector<point_groups_t>& pointsGroups,
                                             List<sample_list_t*>& sllist);
};

#endif  /* __geo_indexed_raster__ */
