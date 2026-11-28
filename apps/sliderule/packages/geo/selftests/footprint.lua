local runner = require("test_executive")
local srcfile, dirpath = runner.srcscript()
local base64 = require("base64")

-- Setup --

-- The footprint option returns the area-weighted mean of the raster over a rectangle
-- or an ellipse centered on the sampled point. The size is given in meters on the
-- ground, and the heading (degrees east of true north) sets the direction of the length.
--
-- Rasters:
--   planar_ramp_1m.tif              101x101 plane on a 1 meter UTM zone 12N grid
--   footprint_blocks_utm_1m.tif     101x101, 1 meter, UTM zone 12N; 5x5 pixel blocks of
--                                   random values, so the mean depends on the position,
--                                   size and direction of the footprint; nodata (-9999)
--                                   in columns 70..79 of rows 20..29
--   footprint_blocks_polar_2m.tif   81x81, 2 meters, polar stereographic (EPSG:3413) at
--                                   110W 80N, where grid north is 65 degrees from true north
--   footprint_blocks_geo_1s.tif     21x21, 1 arc second, geographic at 10E 60N, where a
--                                   pixel is about 15 by 31 meters: larger than the
--                                   footprint is wide, and not square on the ground
--
-- The expected values come from an independent calculation: the outline of the footprint
-- is stepped out on the ellipsoid with geodesics, projected with the same PROJ pipeline
-- that is handed to the sampler below, and intersected with each pixel square by a
-- polygon library. The pipelines are pure map projections, so the test does not depend
-- on which datum transformation PROJ selects. The projected ones start with an axis swap
-- because the points are in EPSG:7912, whose axis order is latitude first. The geographic
-- raster is in EPSG:4326, which has the same axis order, so its pipeline changes nothing.

local head = "+proj=pipeline +step +proj=axisswap +order=2,1 +step +proj=unitconvert +xy_in=deg +xy_out=rad +step "
local pipelines = {
    ["planar_ramp_1m.tif"]              = head.."+proj=utm +zone=12 +ellps=GRS80",
    ["footprint_blocks_utm_1m.tif"]     = head.."+proj=utm +zone=12 +ellps=GRS80",
    ["footprint_blocks_polar_2m.tif"]   = head.."+proj=stere +lat_0=90 +lat_ts=70 +lon_0=-45 +ellps=GRS80",
    ["footprint_blocks_geo_1s.tif"]     = "+proj=pipeline +step +proj=unitconvert +xy_in=deg +xy_out=deg"
}

local cases = {
    {raster="planar_ramp_1m.tif", lon=-108.2246676369, lat=39.0856603537, heading=30.0, length=40, width=11, shape="rectangle", value=999.962488813, coverage=1.000000000},
    {raster="planar_ramp_1m.tif", lon=-108.2246676369, lat=39.0856603537, heading=nil, length=25, width=25, shape="ellipse", value=999.962574240, coverage=1.000000000},
    {raster="footprint_blocks_utm_1m.tif", lon=-108.2246676369, lat=39.0856603537, heading=0.0, length=40, width=11, shape="rectangle", value=7.975026705, coverage=1.000000000},
    {raster="footprint_blocks_utm_1m.tif", lon=-108.2246676369, lat=39.0856603537, heading=30.0, length=40, width=11, shape="rectangle", value=6.439025824, coverage=1.000000000},
    {raster="footprint_blocks_utm_1m.tif", lon=-108.2246676369, lat=39.0856603537, heading=-30.0, length=40, width=11, shape="rectangle", value=6.221704672, coverage=1.000000000},
    {raster="footprint_blocks_utm_1m.tif", lon=-108.2246676369, lat=39.0856603537, heading=90.0, length=40, width=11, shape="rectangle", value=7.691203833, coverage=1.000000000},
    {raster="footprint_blocks_utm_1m.tif", lon=-108.2246676369, lat=39.0856603537, heading=123.4, length=40, width=11, shape="rectangle", value=6.081104528, coverage=1.000000000},
    {raster="footprint_blocks_utm_1m.tif", lon=-108.2246676369, lat=39.0856603537, heading=30.0, length=40, width=11, shape="ellipse", value=5.960004277, coverage=1.000000000},
    {raster="footprint_blocks_utm_1m.tif", lon=-108.2246676369, lat=39.0856603537, heading=nil, length=25, width=25, shape="ellipse", value=5.896632069, coverage=1.000000000},
    {raster="footprint_blocks_utm_1m.tif", lon=-108.2244791901, lat=39.0858378473, heading=0.0, length=40, width=11, shape="rectangle", value=7.028368777, coverage=0.969443280},
    {raster="footprint_blocks_utm_1m.tif", lon=-108.2251537005, lat=39.0856755343, heading=90.0, length=40, width=11, shape="rectangle", value=8.516484518, coverage=0.705032319, min_coverage=0.5},
    {raster="footprint_blocks_polar_2m.tif", lon=-110.0000059731, lat=79.9999966581, heading=0.0, length=40, width=11, shape="rectangle", value=7.981339960, coverage=1.000000000},
    {raster="footprint_blocks_polar_2m.tif", lon=-110.0000059731, lat=79.9999966581, heading=60.0, length=40, width=11, shape="rectangle", value=6.739181948, coverage=1.000000000},
    {raster="footprint_blocks_polar_2m.tif", lon=-110.0000059731, lat=79.9999966581, heading=nil, length=25, width=25, shape="ellipse", value=7.651525426, coverage=1.000000000},
    {raster="footprint_blocks_geo_1s.tif", lon=9.9999444444, lat=60.0000277778, heading=20.0, length=40, width=11, shape="rectangle", value=3.259578571, coverage=1.000000000},
    {raster="footprint_blocks_geo_1s.tif", lon=9.9999444444, lat=60.0000277778, heading=nil, length=25, width=25, shape="ellipse", value=2.733228275, coverage=1.000000000},
}

-- The block rasters step by up to 16 between neighboring pixels, so the tolerance
-- corresponds to placing the outline of the footprint within about 0.1 mm. Away from the
-- point the sampler's mapping from ground to pixels is linear and the reference's is not.
local sigma = 1.0e-4

local encoded = {}
local function load(name)
    if not encoded[name] then
        local f = io.open(dirpath.."../data/"..name, "rb")
        assert(f)
        encoded[name] = base64.encode(f:read("*a"))
        f:close()
    end
    return encoded[name]
end

local function sample(case, overrides)
    local data = load(case.raster)
    local samples = {
        elevation_bands = {"1"},
        proj_pipeline = pipelines[case.raster],
        footprint = true,
        footprint_shape = case.shape,
        footprint_length = case.length,
        footprint_width = case.width,
        footprint_min_coverage = case.min_coverage
    }
    for k, v in pairs(overrides or {}) do samples[k] = v end
    local robj = geo.userraster({data = data, length = string.len(data), date = 0, samples = samples})
    runner.assert(robj ~= nil, "failed to create raster", true)
    local tbl, err = robj:sample(case.lon, case.lat, 0, nil, case.heading)
    runner.assert(err == 0, "failed to sample raster", true)
    runner.assert(tbl ~= nil and tbl[1] ~= nil, "failed to sample raster", true)
    return tbl[1]
end

-- Self Test --

runner.unittest("Footprint Mean", function()
    for _, case in ipairs(cases) do
        local s = sample(case)
        local value, coverage = s["footprint_value"], s["footprint_coverage"]
        print(string.format("%-32s %-9s %2dx%2d heading %6s  value %.9f (%.9f)  coverage %.9f (%.9f)",
            case.raster, case.shape, case.length, case.width, tostring(case.heading), value, case.value, coverage, case.coverage))
        runner.assert(math.abs(value - case.value) < sigma, string.format("%s: footprint value = %.9f, expected = %.9f", case.raster, value, case.value))
        runner.assert(math.abs(coverage - case.coverage) < sigma, string.format("%s: footprint coverage = %.9f, expected = %.9f", case.raster, coverage, case.coverage))
    end
end)

-- The mean of a plane over a footprint that is symmetric about the point is the height
-- of the plane at the point, apart from the small effect of whole pixels standing in for
-- the plane along the outline. planar_ramp_1m.tif rises 0.25 m per meter east and 0.125 m
-- per meter north, and the point is 0.2 m west and 0.1 m north of the center of the
-- pixel that holds 1000.0.
runner.unittest("Footprint Mean of a Plane", function()
    local expected = 1000.0 - (0.25 * 0.2) + (0.125 * 0.1)
    for _, case in ipairs({cases[1], cases[2]}) do
        local s = sample(case)
        print(string.format("%-9s value %.9f  plane at the point %.9f  point sample %.3f", case.shape, s["footprint_value"], expected, s["value"]))
        runner.assert(s["value"] == 1000.0, string.format("point sample = %f, expected 1000.0", s["value"]))
        runner.assert(math.abs(s["footprint_value"] - expected) < 1.0e-4, string.format("footprint value = %.9f, expected = %.9f", s["footprint_value"], expected))
    end
end)

-- The footprint value is NaN when the valid part of the footprint is below the minimum
-- coverage (0.9 unless requested otherwise). The coverage is reported either way.
runner.unittest("Footprint Minimum Coverage", function()
    local edge = cases[11]      -- runs past the west edge of the raster, coverage 0.705
    local s = sample(edge, {footprint_min_coverage = 0.9})
    runner.assert(s["footprint_value"] ~= s["footprint_value"], "expected NaN below the minimum coverage")
    runner.assert(math.abs(s["footprint_coverage"] - edge.coverage) < sigma, string.format("coverage = %.9f, expected = %.9f", s["footprint_coverage"], edge.coverage))

    local hole = cases[10]      -- includes part of the nodata block, coverage 0.969
    s = sample(hole, {footprint_min_coverage = 0.99})
    runner.assert(s["footprint_value"] ~= s["footprint_value"], "expected NaN below the minimum coverage")
    s = sample(hole, {footprint_min_coverage = 0.9})
    runner.assert(math.abs(s["footprint_value"] - hole.value) < sigma, string.format("value = %.9f, expected = %.9f", s["footprint_value"], hole.value))
end)

-- A disc has no direction, so it does not need a heading and ignores one. A rectangle,
-- or an ellipse with unequal axes, has no value without a heading.
runner.unittest("Footprint Heading", function()
    local disc = cases[9]
    local s = sample({raster=disc.raster, lon=disc.lon, lat=disc.lat, heading=77.0, length=25, width=25, shape="ellipse"})
    runner.assert(math.abs(s["footprint_value"] - disc.value) < sigma, string.format("disc with a heading = %.9f, expected = %.9f", s["footprint_value"], disc.value))

    for _, shape in ipairs({"rectangle", "ellipse"}) do
        s = sample({raster=disc.raster, lon=disc.lon, lat=disc.lat, heading=nil, length=40, width=11, shape=shape})
        runner.assert(s["footprint_value"] ~= s["footprint_value"], shape.." without a heading: expected NaN")
        runner.assert(s["value"] == s["value"], shape.." without a heading: the point sample must still be returned")
    end
end)

-- The footprint size has no default: a footprint request without it is refused.
runner.unittest("Footprint Parameters", function()
    local data = load("planar_ramp_1m.tif")
    local invalid = {
        {footprint = true},
        {footprint = true, footprint_length = 40},
        {footprint = true, footprint_length = 40, footprint_width = 0},
        {footprint = true, footprint_length = -40, footprint_width = 11},
        {footprint = true, footprint_length = 40, footprint_width = 11, footprint_min_coverage = 1.5}
    }
    for i, samples in ipairs(invalid) do
        local robj = geo.userraster({data = data, length = string.len(data), date = 0, samples = samples})
        runner.assert(robj == nil, string.format("invalid footprint parameters accepted (case %d)", i))
    end

    -- without the footprint option the output has no footprint fields
    local robj = geo.userraster({data = data, length = string.len(data), date = 0, samples = {elevation_bands = {"1"}}})
    runner.assert(robj ~= nil, "failed to create raster", true)
    local tbl, err = robj:sample(cases[1].lon, cases[1].lat, 0)
    runner.assert(err == 0 and tbl ~= nil and tbl[1] ~= nil, "failed to sample raster", true)
    runner.assert(tbl[1]["footprint_value"] == nil, "unexpected footprint value")
end)

-- Report Results --

runner.report()
