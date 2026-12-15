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
#include "SystemConfig.h"

/******************************************************************************
 * CLASS METHODS
 ******************************************************************************/

/*----------------------------------------------------------------------------
 * getBuildInformation
 *----------------------------------------------------------------------------*/
const char* SystemConfig::getBuildInformation (void)
{
    return BUILDINFO;
}

/*----------------------------------------------------------------------------
 * getLibraryVersion
 *----------------------------------------------------------------------------*/
const char* SystemConfig::getLibraryVersion (void)
{
    return LIBID;
}

/*----------------------------------------------------------------------------
 * luaPopulate - (<parameter table>)
 *----------------------------------------------------------------------------*/
int SystemConfig::luaPopulate (lua_State* L)
{
    bool status = true;

    try
    {
        settings().fromLua(L, 1);
    }
    catch(const RunTimeException& e)
    {
        mlog(e.level(), "Error populating system configuration: %s", e.what());
        status = false;
    }

    lua_pushboolean(L, status);
    return 1;
}

/*----------------------------------------------------------------------------
 * luaGetField - (<field_name>)
 *----------------------------------------------------------------------------*/
int SystemConfig::luaGetField (lua_State* L)
{
    try
    {
        const char* field_name = LuaObject::getLuaString(L, 1);
        return settings().fields[field_name].field->toLua(L);
    }
    catch(const RunTimeException& e)
    {
        mlog(DEBUG, "unable to retrieve field: %s", e.what());
        lua_pushnil(L);
    }

    return 1;
}

/*----------------------------------------------------------------------------
 * luaSetField - (<field_name>, <value>)
 *----------------------------------------------------------------------------*/
int SystemConfig::luaSetField (lua_State* L)
{
    bool status = true;

    try
    {
        const char* field_name = LuaObject::getLuaString(L, 1);
        settings().fields[field_name].field->fromLua(L, 2);
    }
    catch(const RunTimeException& e)
    {
        mlog(e.level(), "error retrieving field: %s", e.what());
        status = false;
    }

    lua_pushboolean(L, status);
    return 1;
}

/*----------------------------------------------------------------------------
 * Constructor
 *----------------------------------------------------------------------------*/
SystemConfig::SystemConfig(void):
    FieldMap<Field> ({
        {"log_format",                  &logFormat,                 "Format used for writing out logs"},
        {"log_level",                   &logLevel,                  "Minimum log level required to generate log message"},
        {"trace_level",                 &traceLevel,                "Minimum trace level required to generate trace message; only in debug builds"},
        {"telemetry_level",             &telemetryLevel,            "Minimum telemetry level required to generate telemetry message"},
        {"alert_level",                 &alertLevel,                "Minimum alert level required to generate alert message"},
        {"app_port",                    &appPort,                   "IP port number SlideRule application server binds to"},
        {"authenticate_to_nsidc",       &authenticateToNSIDC,       "Boolean controlling if servers maintain credentials for NSIDC assets"},
        {"authenticate_to_ornldaac",    &authenticateToORNLDAAC,    "Boolean controlling if servers maintain credentials for ORNL DAAC assets"},
        {"authenticate_to_lpdaac",      &authenticateToLPDAAC,      "Boolean controlling if servers maintain credentials for LP DAAC assets"},
        {"authenticate_to_podaac",      &authenticateToPODAAC,      "Boolean controlling if servers maintain credentials for PO DAAC assets"},
        {"authenticate_to_asf",         &authenticateToASF,         "Boolean controlling if servers maintain credentials for ASF assets"},
        {"register_as_service",         &registerAsService,         "Boolean controlling if servers register with the intelligent load balancer as a service"},
        {"memory_threshold",            &memoryThreshold,           "Maximum system memory usage before requests are rejected"},
        {"msgq_depth",                  &msgQDepth,                 "Default message queue depth for all internal message queues created by the system"},
        {"in_cloud",                    &inCloud,                   "Flag indicating if the servers detect they are running in a cloud environment"},
        {"publish_timeout_ms",          &publishTimeoutMs,          "Default timeout for posting messages to an internal message queue"},
        {"request_timeout_sec",         &requestTimeoutSec,         "Default timeout for all request related timeout values"},
        {"ams_lambda_namespace",        &amsLambdaNamespace,        "Namespace for AMS lambda functions"},
        {"ipv4",                        &ipv4,                      "IP address (version 4) of the server"},
        {"environment_version",         &environmentVersion,        "Version of the infrastructure that deployed the server"},
        {"project_bucket",              &projectBucket,             "Private S3 bucket that holds system configuration and data assets"},
        {"project_folder",              &projectFolder,             "Folder in private S3 bucket that holds system configuration and data assets"},
        {"project_region",              &projectRegion,             "AWS region the server is running in"},
        {"orchestrator",                &orchestrator,              "URL of the orchestration application running inside the intelligent load balancer"},
        {"alert_stream",                &alertStream,               "Name of the system alery stream for posting alert messages"},
        {"telemetry_stream",            &telemetryStream,           "Name of the system telemetry stream for posting telemetry messages"},
        {"cluster",                     &cluster,                   "Name of the cluster the server belongs to"},
        {"service",                     &service,                   "Orchestrator service the node registers to"},
        {"domain",                      &domain,                    "Domain name associated with the intelligent load balancer the server is registered with"},
        {"container_registry",          &containerRegistry,         "Name of the Docker container registry used by the SlideRule application"},
        {"ams_lambda_endpoint",         &amsLambdaEndpoint,         "URL the AMS lambda functions are invoked at, e.g. a local AMS server; empty for AWS"}
    })
{
    // populate environment variables
    setIfProvidedFormat(logFormat, "LOG_FORMAT");
    setIfProvidedLevel(logLevel, "LOG_LEVEL");
    setIfProvided(ipv4, "IPV4");
    setIfProvided(environmentVersion, "ENVIRONMENT_VERSION");
    setIfProvided(projectBucket, "PROJECT_BUCKET");
    setIfProvided(projectFolder, "PROJECT_FOLDER");
    setIfProvided(projectRegion, "PROJECT_REGION");
    setIfProvided(orchestrator, "ORCHESTRATOR");
    setIfProvided(alertStream, "ALERT_STREAM");
    setIfProvided(telemetryStream, "TELEMETRY_STREAM");
    setIfProvided(cluster, "CLUSTER");
    setIfProvided(service, "SERVICE");
    setIfProvided(domain, "DOMAIN");
    setIfProvided(containerRegistry, "CONTAINER_REGISTRY");
    setIfProvided(amsLambdaEndpoint, "AMS_LAMBDA_ENDPOINT");
}

/*----------------------------------------------------------------------------
 * Destructor
 *----------------------------------------------------------------------------*/
SystemConfig::~SystemConfig(void) = default;

/*----------------------------------------------------------------------------
 * setIfProvided
 *----------------------------------------------------------------------------*/
void SystemConfig::setIfProvided(FieldElement<string>& field, const char* env)
{
    const char* str = getenv(env); // NOLINT(concurrency-mt-unsafe)
    if(str) field = str;
}

/*----------------------------------------------------------------------------
 * setIfProvidedBool
 *----------------------------------------------------------------------------*/
void SystemConfig::setIfProvidedBool(FieldElement<bool>& field, const char* env)
{
    const char* str = getenv(env); // NOLINT(concurrency-mt-unsafe)
    if(str)
    {
        if(StringLib::match(str, "true")) field = true;
        else if(StringLib::match(str, "false")) field = false;
    }
}

/*----------------------------------------------------------------------------
 * setIfProvidedFormat
 *----------------------------------------------------------------------------*/
void SystemConfig::setIfProvidedFormat(FieldElement<event_format_t>& field, const char* env)
{
    const char* str = getenv(env); // NOLINT(concurrency-mt-unsafe)
    if(str) convertFromStr(str, field.value);
}

/*----------------------------------------------------------------------------
 * setIfProvidedLevel
 *----------------------------------------------------------------------------*/
void SystemConfig::setIfProvidedLevel(FieldElement<event_level_t>& field, const char* env)
{
    const char* str = getenv(env); // NOLINT(concurrency-mt-unsafe)
    if(str) convertFromStr(str, field.value);
}

/******************************************************************************
 * FUNCTIONS
 ******************************************************************************/

/*----------------------------------------------------------------------------
 * convertToJson - SystemConfig::event_format_t
 *----------------------------------------------------------------------------*/
string convertToJson(const SystemConfig::event_format_t& v)
{
    switch(v)
    {
        case SystemConfig::TEXT:    return "\"FMT_TEXT\"";
        case SystemConfig::CLOUD:   return "\"FMT_CLOUD\"";
        default:                    return "\"FMT_TEXT\"";
    }
}

/*----------------------------------------------------------------------------
 * convertToLua - SystemConfig::event_format_t
 *----------------------------------------------------------------------------*/
int convertToLua(lua_State* L, const SystemConfig::event_format_t& v)
{
    switch(v)
    {
        case SystemConfig::TEXT:    lua_pushstring(L, "FMT_TEXT");  break;
        case SystemConfig::CLOUD:   lua_pushstring(L, "FMT_CLOUD"); break;
        default:                    lua_pushstring(L, "FMT_TEXT");  break;
    }
    return 1;
}

/*----------------------------------------------------------------------------
 * convertFromLua - SystemConfig::event_format_t
 *----------------------------------------------------------------------------*/
void convertFromLua(lua_State* L, int index, SystemConfig::event_format_t& v)
{
    if(lua_isnumber(L, index))
    {
        v = static_cast<SystemConfig::event_format_t>(LuaObject::getLuaInteger(L, index));
    }
    else if(lua_isstring(L, index))
    {
        const char* str = LuaObject::getLuaString(L, index);
        convertFromStr(str, v);
   }
}

/*----------------------------------------------------------------------------
 * convertFromStr - SystemConfig::event_format_t
 *----------------------------------------------------------------------------*/
void convertFromStr(const char* str, SystemConfig::event_format_t& v)
{
    if(StringLib::match(str, "FMT_TEXT")) v = SystemConfig::TEXT;
    else if(StringLib::match(str, "FMT_CLOUD")) v = SystemConfig::CLOUD;
}

/*----------------------------------------------------------------------------
 * convertToJson - event_level_t
 *----------------------------------------------------------------------------*/
string convertToJson(const event_level_t& v)
{
    switch(v)
    {
        case DEBUG:     return "\"DEBUG\"";
        case INFO:      return "\"INFO\"";
        case WARNING:   return "\"WARNING\"";
        case ERROR:     return "\"ERROR\"";
        case CRITICAL:  return "\"CRITICAL\"";
        default:        return "\"INVALID_EVENT_LEVEL\"";
    }
}

/*----------------------------------------------------------------------------
 * convertToLua - event_level_t
 *----------------------------------------------------------------------------*/
int convertToLua(lua_State* L, const event_level_t& v)
{
    switch(v)
    {
        case DEBUG:     lua_pushstring(L, "DEBUG");                 break;
        case INFO:      lua_pushstring(L, "INFO");                  break;
        case WARNING:   lua_pushstring(L, "WARNING");               break;
        case ERROR:     lua_pushstring(L, "ERROR");                 break;
        case CRITICAL:  lua_pushstring(L, "CRITICAL");              break;
        default:        lua_pushstring(L, "INVALID_EVENT_LEVEL");   break;
    }
    return 1;
}

/*----------------------------------------------------------------------------
 * convertFromLua - event_level_t
 *----------------------------------------------------------------------------*/
void convertFromLua(lua_State* L, int index, event_level_t& v)
{
    if(lua_isnumber(L, index))
    {
        v = static_cast<event_level_t>(LuaObject::getLuaInteger(L, index));
    }
    else if(lua_isstring(L, index))
    {
        const char* str = LuaObject::getLuaString(L, index);
        convertFromStr(str, v);
   }
}

/*----------------------------------------------------------------------------
 * convertFromStr - event_level_t
 *----------------------------------------------------------------------------*/
void convertFromStr(const char* str, event_level_t& v)
{
    if(StringLib::match(str, "DEBUG")) v = DEBUG;
    else if(StringLib::match(str, "INFO")) v = INFO;
    else if(StringLib::match(str, "WARNING")) v = WARNING;
    else if(StringLib::match(str, "ERROR")) v = ERROR;
    else if(StringLib::match(str, "CRITICAL")) v = CRITICAL;
    else v = INVALID_EVENT_LEVEL;
}
