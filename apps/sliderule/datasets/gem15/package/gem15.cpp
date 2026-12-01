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
#include "gem15.h"

/******************************************************************************
 * DEFINES
 ******************************************************************************/

#define LUA_GEM15_LIBNAME             "gem15"
#define LUA_GEM15_DSM_RASTER_NAME     "gem15-dsm"
#define LUA_GEM15_DSM_P5_RASTER_NAME  "gem15-dsm-p5"
#define LUA_GEM15_DSM_P50_RASTER_NAME "gem15-dsm-p50"
#define LUA_GEM15_DSM_P95_RASTER_NAME "gem15-dsm-p95"
#define LUA_GEM15_DSM_STD_RASTER_NAME "gem15-dsm-std"
#define LUA_GEM15_DTM_RASTER_NAME     "gem15-dtm"

/******************************************************************************
 * LOCAL FUNCTIONS
 ******************************************************************************/

/*----------------------------------------------------------------------------
 * gem15_open
 *----------------------------------------------------------------------------*/
int gem15_open (lua_State *L)
{
    static const struct luaL_Reg gem15_functions[] = {
        {NULL, NULL}
    };

    /* Set Library */
    luaL_newlib(L, gem15_functions);

    return 1;
}

/******************************************************************************
 * EXPORTED FUNCTIONS
 ******************************************************************************/

extern "C" {
void initgem15(void)
{
    /* Register Rasters */
    RasterObject::registerRaster(LUA_GEM15_DSM_RASTER_NAME,     Gem15Raster::create<Gem15Raster::DSM>);
    RasterObject::registerRaster(LUA_GEM15_DSM_P5_RASTER_NAME,  Gem15Raster::create<Gem15Raster::DSM_P5>);
    RasterObject::registerRaster(LUA_GEM15_DSM_P50_RASTER_NAME, Gem15Raster::create<Gem15Raster::DSM_P50>);
    RasterObject::registerRaster(LUA_GEM15_DSM_P95_RASTER_NAME, Gem15Raster::create<Gem15Raster::DSM_P95>);
    RasterObject::registerRaster(LUA_GEM15_DSM_STD_RASTER_NAME, Gem15Raster::create<Gem15Raster::DSM_STD>);
    RasterObject::registerRaster(LUA_GEM15_DTM_RASTER_NAME,     Gem15Raster::create<Gem15Raster::DTM>);

    /* Extend Lua */
    LuaEngine::extend(LUA_GEM15_LIBNAME, gem15_open, LIBID);

    /* Display Status */
    print2term("%s package initialized (%s)\n", LUA_GEM15_LIBNAME, LIBID);
}

void deinitgem15 (void)
{
}
}
