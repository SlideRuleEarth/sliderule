local runner = require("test_executive")
local srcfile, dirpath = runner.srcscript()
local base64 = require("base64")

-- Setup --

-- planar_ramp_1m.tif is a synthetic 101x101 Float32 plane on a 1 meter UTM zone 12N
-- grid (EPSG:32612): dz/dx = 0.25 m/m to the east, dz/dy = 0.125 m/m to the north.
-- Every value is an exact multiple of 0.125, so the raster carries the plane without
-- rounding.  The slope of a plane does not depend on the size of the window used to
-- estimate it, so the same slope must be returned at every slope_scale_length.
local expSlope = 15.616129405024543   -- atan(hypot(0.25, 0.125)) in degrees
local sigma = 1.0e-6

local lon = -108.2246653625
local lat =   39.0856593976

-- Self Test --

runner.unittest("Slope Scale Length", function()

    -- open raster
    local f = io.open(dirpath.."../data/planar_ramp_1m.tif", "rb")
    assert(f)
    local rasterfile = f:read("*a")
    f:close()
    local encodedRaster = base64.encode( rasterfile )
    local len = string.len(encodedRaster)

    -- slope_scale_length in meters and the expected number of pixels in the window
    local scales = {{0, 9}, {20, 441}, {40, 1681}}

    for _, scale in ipairs(scales) do
        local length, count = scale[1], scale[2]

        local params = {
            data = encodedRaster,
            length = len,
            date = 0,
            samples = {
                elevation_bands = {"1"},
                slope_aspect = true,
                slope_scale_length = length
            }
        }
        local robj = geo.userraster(params)
        runner.assert(robj ~= nil)

        -- sample
        local tbl, err = robj:sample(lon, lat, 0)
        runner.assert(err == 0, "failed to sample raster", true)
        runner.assert(tbl ~= nil, "failed to sample raster", true)

        local slope = tbl[1]["slope"]
        local slope_count = tbl[1]["slope_count"]
        print(string.format("slope_scale_length = %4d  slope: %.9f  slope_count: %d", length, slope, slope_count))

        runner.assert(slope_count == count, string.format("slope_count = %d, expected = %d", slope_count, count))
        runner.assert(math.abs(slope - expSlope) < sigma, string.format("slope = %f, expected = %f, error = %f", slope, expSlope, math.abs(slope - expSlope)))
    end
end)

-- planar_ramp_nodata_1m.tif is planar_ramp_1m.tif shifted up by 4000 meters (still exact
-- in float32) with nodata = -9999 in two places:
--   * a 3x3 block at pixels (55..57, 55..57), southeast of the raster center; windows that
--     include it are asymmetric, which must not bias the slope (the fit has an intercept,
--     so the absolute elevation cannot leak into the gradient)
--   * rows 15..25 of columns 10..30, except row 20; every 3x3 window centered within a few
--     pixels of (20,20) has valid pixels on one row only (or none), so no plane can be fit
--     and the result is NaN
-- The points are given in ITRF2014 (EPSG:7912), and the transform to WGS 84 moves them by
-- about a pixel (the center point lands on pixel (51,51)), so the expected counts hold for
-- any landing within about two pixels. Band 1 is an elevation band, so the transform's
-- vertical shift (about -0.83 m here) is applied to it; nodata must be tested before that
-- shift, or the nodata pixels count as valid heights.
local expAspect = 243.43494882292202  -- downslope toward -(0.25, 0.125), CW from north

-- planar_ramp_nannodata_1m.tif holds the same pixels with nodata flagged as NaN.
-- planar_ramp_nanholes_1m.tif holds NaN in the same pixels but keeps nodata = -9999, so the
-- NaN pixels are not flagged by the nodata value; a NaN pixel is never a valid height.
-- planar_ramp_infnodata_1m.tif holds -inf in the same pixels with nodata flagged as -inf; a
-- comparison against an infinite nodata value must not reject the finite pixels.
-- All four encodings must give identical results.
local nodataFiles = {"planar_ramp_nodata_1m.tif", "planar_ramp_nannodata_1m.tif", "planar_ramp_nanholes_1m.tif", "planar_ramp_infnodata_1m.tif"}

local function openRaster(name, samples)
    local f = io.open(dirpath.."../data/"..name, "rb")
    assert(f)
    local rasterfile = f:read("*a")
    f:close()
    local encodedRaster = base64.encode( rasterfile )
    return geo.userraster({data = encodedRaster, length = string.len(encodedRaster), date = 0, samples = samples})
end

runner.unittest("Slope With Nodata In Window", function()

    -- slope_scale_length in meters and the expected number of valid pixels in the window
    local scales = {{0, 9}, {20, 432}, {40, 1672}}

    for _, name in ipairs(nodataFiles) do
        for _, scale in ipairs(scales) do
            local length, count = scale[1], scale[2]

            local robj = openRaster(name, {elevation_bands = {"1"}, slope_aspect = true, slope_scale_length = length})
            runner.assert(robj ~= nil)

            -- sample the center pixel
            local tbl, err = robj:sample(lon, lat, 0)
            runner.assert(err == 0, "failed to sample raster", true)
            runner.assert(tbl ~= nil, "failed to sample raster", true)

            local slope = tbl[1]["slope"]
            local aspect = tbl[1]["aspect"]
            local slope_count = tbl[1]["slope_count"]
            print(string.format("%s slope_scale_length = %4d  value: %.6f  slope: %.9f  aspect: %.9f  slope_count: %d", name, length, tbl[1]["value"], slope, aspect, slope_count))

            runner.assert(tbl[1]["value"] == tbl[1]["value"], string.format("%s: the point value at a valid pixel is nan", name))
            runner.assert(slope_count == count, string.format("slope_count = %d, expected = %d", slope_count, count))
            runner.assert(math.abs(slope - expSlope) < sigma, string.format("slope = %f, expected = %f, error = %f", slope, expSlope, math.abs(slope - expSlope)))
            runner.assert(math.abs(aspect - expAspect) < sigma, string.format("aspect = %f, expected = %f, error = %f", aspect, expAspect, math.abs(aspect - expAspect)))
        end

        -- a 3x3 window near pixel (20,20) has valid pixels on one row only, which is degenerate
        local robj = openRaster(name, {elevation_bands = {"1"}, slope_aspect = true, slope_scale_length = 0})
        runner.assert(robj ~= nil)
        local tbl, err = robj:sample(-108.2250012386, 39.0859376688, 0)
        runner.assert(err == 0, "failed to sample raster", true)
        runner.assert(tbl ~= nil, "failed to sample raster", true)
        local slope = tbl[1]["slope"]
        local slope_count = tbl[1]["slope_count"]
        print(string.format("%s degenerate window  slope: %f  slope_count: %d", name, slope, slope_count))
        runner.assert(slope ~= slope, string.format("slope = %f, expected = nan", slope))
        runner.assert(slope_count == 0, string.format("slope_count = %d, expected = 0", slope_count))
    end
end)

runner.unittest("Zonal Stats With Nodata In Window", function()

    -- a 10 meter radius around the center pixel overlaps the 3x3 nodata block
    local counts, means = {}, {}
    for i, name in ipairs(nodataFiles) do
        local robj = openRaster(name, {elevation_bands = {"1"}, zonal_stats = true, radius = 10})
        runner.assert(robj ~= nil)
        local tbl, err = robj:sample(lon, lat, 0)
        runner.assert(err == 0, "failed to sample raster", true)
        runner.assert(tbl ~= nil, "failed to sample raster", true)
        counts[i] = tbl[1]["count"]
        means[i] = tbl[1]["mean"]
        print(string.format("%s zonal count: %d  mean: %.6f", name, tbl[1]["count"], tbl[1]["mean"]))
        runner.assert(counts[i] > 0, string.format("zonal count = %d, expected > 0", counts[i]))
    end
    for i = 2, #nodataFiles do
        runner.assert(counts[i] == counts[1], string.format("zonal count = %d for %s, %d for %s", counts[i], nodataFiles[i], counts[1], nodataFiles[1]))
        runner.assert(math.abs(means[i] - means[1]) < sigma, string.format("zonal mean = %f for %s, %f for %s", means[i], nodataFiles[i], means[1], nodataFiles[1]))
    end
end)

-- Report Results --

runner.report()
