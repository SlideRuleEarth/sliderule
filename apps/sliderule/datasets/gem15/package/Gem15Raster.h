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

#ifndef __gem15_raster__
#define __gem15_raster__

/******************************************************************************
 * INCLUDES
 ******************************************************************************/

#include "GeoIndexedRaster.h"

/******************************************************************************
 * GEM-15 RASTER CLASS
 *
 *  GEM-15 is a global 15 meter surface (DSM) and terrain (DTM) elevation model
 *  distributed as Cloud-Optimized GeoTIFFs, one tile per 1x1 degree cell, each
 *  stored in its local WGS 84 UTM zone with heights referenced to the EGM96
 *  geoid. The DSM file holds five bands (mean, 5th/50th/95th percentiles and
 *  standard deviation of the native sub-cell elevations); the DTM file holds
 *  one band. Each layer is exposed as its own asset so that the vertical
 *  datum transformation is applied to elevation layers only.
 ******************************************************************************/

class Gem15Raster: public GeoIndexedRaster
{
    public:

        /*--------------------------------------------------------------------
         * Typedefs
         *--------------------------------------------------------------------*/

        typedef enum {
            DSM         = 0,
            DSM_P5      = 1,
            DSM_P50     = 2,
            DSM_P95     = 3,
            DSM_STD     = 4,
            DTM         = 5,
            NUM_LAYERS  = 6
        } layer_t;

        /*--------------------------------------------------------------------
         * Methods
         *--------------------------------------------------------------------*/

        template <layer_t LAYER>
        static RasterObject* create(lua_State* L, RequestParameters* rqst_parms, const char* key)
                          { return new Gem15Raster(L, rqst_parms, key, LAYER); }

    protected:

        /*--------------------------------------------------------------------
         * Methods
         *--------------------------------------------------------------------*/

                Gem15Raster     (lua_State* L, RequestParameters* rqst_parms, const char* key, layer_t _layer);
               ~Gem15Raster     (void) override;

        void    getIndexFile    (const vector<point_info_t>* points, string& file) final;
        bool    findRasters     (raster_finder_t* finder) final;
        void    resolveBands    (vector<string>& bands) final;

        static OGRErr overrideTargetCRS (OGRSpatialReference& target, const void* param=NULL);

    private:

        /*--------------------------------------------------------------------
         * Types
         *--------------------------------------------------------------------*/

        typedef struct {
            const char* file;       // file name in the tile directory: dsm or dtm
            int         band;       // band number in that file
            bool        elevation;  // band holds heights that need the vertical datum transform
        } layer_info_t;

        /*--------------------------------------------------------------------
         * Constants
         *--------------------------------------------------------------------*/

        static const layer_info_t layers[NUM_LAYERS];
        static const char* EGM96_ITRF2014_WKT;
        static const int ITRF2014_GEOG2D_EPSG = 9000;

        /*--------------------------------------------------------------------
         * Data
         *--------------------------------------------------------------------*/

        const layer_info_t& layer;
        string filePath;
        string indexFile;
};

#endif  /* __gem15_raster__ */
