-------------------------------------------------------
-- initialization
-------------------------------------------------------
local json      = require("json")
local parms     = json.decode(arg[1])

-------------------------------------------------------
-- main
-------------------------------------------------------
local function main()

    -- url decode helper function
    local function url_decode(s)
        s = s:gsub("+", " ")
        s = s:gsub("%%(%x%x)", function(hex)
            return string.char(tonumber(hex, 16))
        end)
        return s
    end

    -- parse url for path and parms
    local query_parms = {}
    local path, query = _rqst.arg:match("^([^?]*)%??(.*)$")
    for pair in query:gmatch("[^&]+") do
        local key, val = pair:match("^([^=]*)=?(.*)$")
        if key ~= "" then
            query_parms[url_decode(key)] = url_decode(val)
        end
    end

    -- add url parameters to request parameters
    for k, v in pairs(query_parms) do
        parms[k] = v
    end

    -- call AMS and return response
    return core.ams(path, json.encode(parms), parms["timeout"])
end

-------------------------------------------------------
-- endpoint
-------------------------------------------------------
return {
    main = main,
    parms = nil,
    name = "Asset Metadata Service",
    description = "Pass-through to Asset Metadata Service API",
    logging = core.INFO,
    roles = {},
    signed = false,
    inputs = {"json"},
    outputs = {"json"},
    schema = {
        tags = "a-series, core",
        request = [["application/json": {
            "schema": {
                "type": "object",
                "description": "See AMS specification for details"
            }
        }]],
        response = [["application/json": {
            "schema": {
                "type": "object",
                "description": "See AMS specification for details"
            }
        }]]
    }
}
