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

#ifndef __system_config__
#define __system_config__

/******************************************************************************
 * INCLUDES
 ******************************************************************************/

#include "OsApi.h"
#include "LuaEngine.h"
#include "FieldMap.h"
#include "FieldElement.h"
#include "FieldList.h"

/******************************************************************************
 * SINGLETON CLASS
 ******************************************************************************/

class SystemConfig: public FieldMap<Field>
{
    public:

        /*--------------------------------------------------------------------
         * Types
         *--------------------------------------------------------------------*/

        typedef enum {
            TEXT,
            CLOUD,
        } event_format_t;

        /*--------------------------------------------------------------------
         * Methods
         *--------------------------------------------------------------------*/

        static const char* getBuildInformation  (void);
        static const char* getLibraryVersion    (void);

        static int luaPopulate (lua_State* L);
        static int luaGetField (lua_State* L);
        static int luaSetField (lua_State* L);

        static SystemConfig& settings(void) {
            static SystemConfig instance;
            return instance;
        }

        // Delete copy and move semantics
        SystemConfig(const SystemConfig&) = delete;
        SystemConfig& operator=(const SystemConfig&) = delete;
        SystemConfig(SystemConfig&&) = delete;
        SystemConfig& operator=(SystemConfig&&) = delete;

        /*--------------------------------------------------------------------
         * Data
         *--------------------------------------------------------------------*/

        FieldElement<event_format_t>    logFormat                   {TEXT};
        FieldElement<event_level_t>     logLevel                    {INFO};
        FieldElement<event_level_t>     traceLevel                  {INFO};
        FieldElement<event_level_t>     telemetryLevel              {INFO};
        FieldElement<event_level_t>     alertLevel                  {INFO};
        FieldElement<int>               appPort                     {9081};
        FieldElement<bool>              authenticateToNSIDC         {false};
        FieldElement<bool>              authenticateToORNLDAAC      {false};
        FieldElement<bool>              authenticateToLPDAAC        {false};
        FieldElement<bool>              authenticateToPODAAC        {false};
        FieldElement<bool>              authenticateToASF           {false};
        FieldElement<bool>              registerAsService           {true};
        FieldElement<float>             memoryThreshold             {0.85};
        FieldElement<int>               msgQDepth                   {10000};
        FieldElement<bool>              inCloud                     {false};
        FieldElement<int>               publishTimeoutMs            {60000}; // 1 minute
        FieldElement<int>               requestTimeoutSec           {600}; // 10 minutes
        FieldElement<int>               requestMaxResources         {300};
        FieldElement<int>               signedRequestTimeWindow     {60}; // seconds
        FieldElement<string>            stagingAsset                {"sliderule-stage"};
        FieldElement<string>            amsLambdaNamespace          {"slideruleearth"};

        // ENVIRONMENT VARIABLES
        FieldElement<string>            ipv4;
        FieldElement<string>            environmentVersion;
        FieldElement<string>            projectBucket;
        FieldElement<string>            projectFolder;
        FieldElement<string>            projectRegion;
        FieldElement<string>            orchestrator;
        FieldElement<string>            alertStream;
        FieldElement<string>            telemetryStream;
        FieldElement<string>            cluster;
        FieldElement<string>            service;
        FieldElement<string>            domain;
        FieldElement<string>            containerRegistry;
        FieldElement<string>            amsLambdaEndpoint; // empty uses aws; otherwise the url of a local ams server (apps/ams/local.py)

    private:

        /*--------------------------------------------------------------------
         * Methods
         *--------------------------------------------------------------------*/

        SystemConfig ();
        virtual ~SystemConfig  (void) override;
        static void setIfProvided(FieldElement<string>& field, const char* env);
        static void setIfProvidedBool(FieldElement<bool>& field, const char* env);
        static void setIfProvidedFormat(FieldElement<event_format_t>& field, const char* env);
        static void setIfProvidedLevel(FieldElement<event_level_t>& field, const char* env);
};

/******************************************************************************
 * FUNCTIONS
 ******************************************************************************/

string convertToJson(const SystemConfig::event_format_t& v);
int convertToLua(lua_State* L, const SystemConfig::event_format_t& v);
void convertFromLua(lua_State* L, int index, SystemConfig::event_format_t& v);
void convertFromStr(const char* str, SystemConfig::event_format_t& v);

string convertToJson(const event_level_t& v);
int convertToLua(lua_State* L, const event_level_t& v);
void convertFromLua(lua_State* L, int index, event_level_t& v);
void convertFromStr(const char* str, event_level_t& v);

inline uint32_t toEncoding(SystemConfig::event_format_t& v) { (void)v; return Field::INT32; }
inline uint32_t toEncoding(event_level_t& v) { (void)v; return Field::INT32; }

#endif  /* __system_config__ */
