local runner = require("test_executive")
local srcfile, dirpath = runner.srcscript()
local base64 = require("base64")

-- Setup --

-- planar_ramp_1m.tif is a synthetic 101x101 Float32 plane on a 1 meter UTM zone 12N grid
-- with values between 981.25 and 1018.75 m.  planar_ramp_below0_1m.tif holds the same plane
-- lowered by exactly 2000 m, so every pixel is negative, as in bathymetry.  Every value is a
-- multiple of 0.125 and is stored exactly in both rasters, so the zonal statistics of the
-- lowered raster must equal those of the original minus 2000 m (count and spread unchanged).
-- Zonal statistics are computed only for elevation bands, so band 1 is one.  The vertical
-- shift of the point (ITRF2014 to WGS 84) is the same for both rasters and cancels.
local lon = -108.2246653625
local lat =   39.0856593976
local offset = -2000.0
local sigma = 1.0e-6

local function openRaster(name)
    local f = io.open(dirpath.."../data/"..name, "rb")
    assert(f)
    local rasterfile = f:read("*a")
    f:close()
    local encodedRaster = base64.encode(rasterfile)
    local params = {
        data = encodedRaster,
        length = string.len(encodedRaster),
        date = 0,
        samples = {
            elevation_bands = {"1"},
            zonal_stats = true,
            radius = 10
        }
    }
    local robj = geo.userraster(params)
    runner.assert(robj ~= nil, "failed to create userraster "..name, true)
    return robj
end

local function zonalAt(name)
    local tbl, err = openRaster(name):sample(lon, lat, 0)
    runner.assert(err == 0, "failed to sample raster "..name, true)
    runner.assert(tbl ~= nil and tbl[1] ~= nil, "no sample returned from "..name, true)
    local s = tbl[1]
    print(string.format("%-28s count: %d  min: %.6f  max: %.6f  mean: %.6f", name, s["count"], s["min"], s["max"], s["mean"]))
    return s
end

-- Self Test --

runner.unittest("Zonal Stats Below Zero", function()

    local pos = zonalAt("planar_ramp_1m.tif")
    local neg = zonalAt("planar_ramp_below0_1m.tif")

    runner.assert(pos["count"] > 0, string.format("zonal count = %d, expected > 0", pos["count"]))
    runner.assert(neg["count"] == pos["count"], string.format("zonal count = %d, expected %d", neg["count"], pos["count"]))

    -- every pixel of the lowered raster is negative, so its maximum must be negative too
    runner.assert(neg["max"] < 0, string.format("zonal max = %g, expected < 0", neg["max"]))
    runner.assert(neg["max"] >= neg["mean"], string.format("zonal max %f < mean %f", neg["max"], neg["mean"]))

    for _, stat in ipairs({"min", "max", "mean", "median"}) do
        local expected = pos[stat] + offset
        runner.assert(math.abs(neg[stat] - expected) < sigma, string.format("zonal %s = %f, expected %f", stat, neg[stat], expected))
    end
    for _, stat in ipairs({"stdev", "mad"}) do
        runner.assert(math.abs(neg[stat] - pos[stat]) < sigma, string.format("zonal %s = %f, expected %f", stat, neg[stat], pos[stat]))
    end
end)

-- Report Results --

runner.report()
