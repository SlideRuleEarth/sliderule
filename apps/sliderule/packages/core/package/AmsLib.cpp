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

#include "AmsLib.h"
#include "OsApi.h"
#include "SystemConfig.h"
#include "TimeLib.h"
#include "LuaEngine.h"
#include "EndpointObject.h"
#include "StringLib.h"
#include "LambdaFunction.h"

#include <rapidjson/document.h>
#include <rapidjson/writer.h>
#include <rapidjson/stringbuffer.h>

/******************************************************************************
 * AMS LIBRARY CLASS
 ******************************************************************************/

/*----------------------------------------------------------------------------
 * init
 *----------------------------------------------------------------------------*/
void AmsLib::init (void)
{
}

/*----------------------------------------------------------------------------
 * deinit
 *----------------------------------------------------------------------------*/
void AmsLib::deinit (void)
{
}

/*----------------------------------------------------------------------------
 * str2service
 *----------------------------------------------------------------------------*/
AmsLib::service_t AmsLib::str2service (const char* str)
{
    if(StringLib::match(str, "ATL03")) return ATL03;
    else if(StringLib::match(str, "ATL13")) return ATL13;
    else if(StringLib::match(str, "ATL24")) return ATL24;
    else if(StringLib::match(str, "CASALS1B")) return CASALS1B;
    else if(StringLib::match(str, "IS2GT")) return IS2GT;
    else if(StringLib::match(str, "3DEP1M")) return USGS3DEP; // note name difference
    else return INVALID;
}

/*----------------------------------------------------------------------------
 * service2name - note lower case string used to match lamdba function
 *----------------------------------------------------------------------------*/
const char* AmsLib::service2name (service_t service)
{
    switch(service)
    {
        case ATL03: return "atl03";
        case ATL13: return "atl13";
        case ATL24: return "atl24";
        case CASALS1B: return "casals1b";
        case IS2GT: return "is2gt";
        case USGS3DEP: return "usgs3dep";
        default: return "invalid";
    }
}

/*----------------------------------------------------------------------------
 * deinit
 *----------------------------------------------------------------------------*/
AmsLib::rsps_t AmsLib::request (service_t service, const char* parms, int timeout)
{
    // initialize response
    rsps_t rsps;
    rsps.status = false;

    // build function name; lambdas are named by their stacks which are named with the base domain,
    // i.e. the domain without its top level domain (slideruleearth.io --> slideruleearth); a domain
    // without a top level domain (localhost) is used as is (rfind returns npos, and substr keeps it all)
    const string& domain = SystemConfig::settings().domain.value;
    const string base_domain = domain.substr(0, domain.rfind('.'));
    const FString name("ams-%s-%s", base_domain.c_str(), service2name(service));

    // invoke the lambda function and get result (at the configured endpoint, if any, e.g. a local ams server)
    const string result = LambdaFunction::invoke(name.c_str(), parms, timeout, SystemConfig::settings().amsLambdaEndpoint.value.c_str());

    // parse result
    if(result.empty())
    {
        rsps.response = "no response from asset metadata service";
    }
    else
    {
        rapidjson::StringBuffer buffer;

        rapidjson::Document json;
        json.Parse(result.c_str(), result.size());
        if(json.HasParseError() || !json.IsObject())
        {
            rsps.response = "failed to parse response from asset metadata service";
        }
        else if(json.HasMember("error"))
        {
            const rapidjson::Value::ConstMemberIterator itr = json.FindMember("error_description");
            if(itr != json.MemberEnd() && itr->value.IsString())
            {
                rsps.response.assign(itr->value.GetString(), itr->value.GetStringLength());
            }
            else
            {
                rsps.response = "asset metadata service returned an error with no description";
            }
        }
        else
        {
            const rapidjson::Value::ConstMemberIterator itr = json.FindMember("result");
            if(itr == json.MemberEnd())
            {
                rsps.response = "asset metadata service response is missing result";
            }
            else if(itr->value.IsString())
            {
                rsps.response.assign(itr->value.GetString(), itr->value.GetStringLength());
                rsps.status = true;
            }
            else
            {
                rapidjson::Writer<rapidjson::StringBuffer> writer(buffer);
                if(itr->value.Accept(writer))
                {
                    rsps.response = buffer.GetString();
                    rsps.status = true;
                }
                else
                {
                    rsps.response = "failed to serialize result from asset metadata service";
                }
            }
        }
    }

    // return response
    return rsps;
}

/*----------------------------------------------------------------------------
 * luaRequest - ams(<verb>, <resource>, <data>)
 *----------------------------------------------------------------------------*/
int AmsLib::luaRequest(lua_State* L)
{
    try
    {
        // get parameters
        const char* service_str = LuaObject::getLuaString(L, 1);
        const char* parms = LuaObject::getLuaString(L, 2, true, NULL);
        const int timeout = LuaObject::getLuaInteger(L, 3, true, SystemConfig::settings().requestTimeoutSec.value);

        // get service
        const service_t service = str2service(service_str);
        if(service == INVALID)
        {
            throw RunTimeException(CRITICAL, RTE_FAILURE, "unsupported service: %s", service_str);
        }

        // make request
        const rsps_t rsps = request(service, parms, timeout);
        if(!rsps.status)
        {
            throw RunTimeException(CRITICAL, RTE_FAILURE, "%s", rsps.response.c_str());
        }

        // return successful response
        lua_pushlstring(L, rsps.response.c_str(), rsps.response.size());
        lua_pushboolean(L, true);
    }
    catch(const RunTimeException& e)
    {
        // return failure response
        lua_pushstring(L, e.what());
        lua_pushboolean(L, false);
    }

    return 2;
}