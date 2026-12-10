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

#include <aws/core/Aws.h>
#include <aws/core/client/ClientConfiguration.h>
#include <aws/lambda/LambdaClient.h>
#include <aws/lambda/model/InvokeRequest.h>
#include <sstream>

#include "LambdaFunction.h"
#include "OsApi.h"
#include "LuaObject.h"
#include "StringLib.h"
#include "SystemConfig.h"

/******************************************************************************
 * METHODS
 ******************************************************************************/

/*----------------------------------------------------------------------------
 * invoke - "ams-{base domain}-<name>"(<event>) --> response payload
 *----------------------------------------------------------------------------*/
string LambdaFunction::invoke(const char* name, const char* event)
{
    // build function name; the stacks are named with the domain minus its
    // top-level suffix (slideruleearth.io --> slideruleearth), see BASE_DOMAIN
    const string& domain = SystemConfig::settings().domain.value;
    if(domain.empty())
    {
        mlog(CRITICAL, "Unable to invoke lambda function <%s>: domain not set", name);
        return string();
    }
    const string base_domain = domain.substr(0, domain.rfind('.'));
    const FString function_name("ams-%s-%s", base_domain.c_str(), name);

    // setup AWS lambda client
    Aws::Client::ClientConfiguration config;
    config.requestTimeoutMs = INVOKE_TIMEOUT_MS;
    const Aws::Lambda::LambdaClient client(config);

    // build request
    Aws::Lambda::Model::InvokeRequest request;
    request.SetFunctionName(function_name.c_str());
    request.SetInvocationType(Aws::Lambda::Model::InvocationType::RequestResponse);
    const std::shared_ptr<Aws::IOStream> payload = Aws::MakeShared<Aws::StringStream>("LambdaFunction");
    *payload << event;
    request.SetBody(payload);
    request.SetContentType("application/json");

    // invoke lambda function
    auto outcome = client.Invoke(request);
    if(outcome.IsSuccess())
    {
        // read response payload
        Aws::Lambda::Model::InvokeResult result = outcome.GetResultWithOwnership();
        std::stringstream response;
        response << result.GetPayload().rdbuf();

        // function errors (e.g. unhandled exceptions, timeouts) still return a payload describing the error
        if(!result.GetFunctionError().empty())
        {
            mlog(CRITICAL, "Lambda function <%s> failed with %s: %s", function_name.c_str(), result.GetFunctionError().c_str(), response.str().c_str());
            return string();
        }

        // success; return response payload
        return response.str();
    }

    // failure; return empty string
    const auto& error = outcome.GetError();
    mlog(CRITICAL, "Failed to invoke lambda function <%s>: %s - %s", function_name.c_str(), error.GetExceptionName().c_str(), error.GetMessage().c_str());
    return string();
}

/*----------------------------------------------------------------------------
 * luaGet - lambda(<name>, <event>) --> response
 *----------------------------------------------------------------------------*/
int LambdaFunction::luaGet(lua_State* L)
{
    try
    {
        const char* name = LuaObject::getLuaString(L, 1);
        const char* event = LuaObject::getLuaString(L, 2);

        const string response = invoke(name, event);
        if(!response.empty()) lua_pushstring(L, response.c_str());
        else lua_pushnil(L);
    }
    catch(const RunTimeException& e)
    {
        mlog(e.level(), "Error invoking lambda function: %s", e.what());
    }

    return 1;
}
