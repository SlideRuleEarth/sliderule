local runner = require("test_executive")
local srcfile, dirpath = runner.srcscript()
local base64 = require("base64")

-- Setup --

-- Five 16x16 Float32 rasters. Four have 30 meter pixels on UTM zone 12 with the GRS80
-- ellipsoid and no datum, so sampling from EPSG:7912 applies no vertical shift:
--   interp_plane_30m.tif      z = 100 + 0.25*dE + 0.125*dN at the pixel centers, every
--                             value an exact multiple of 0.125; nodata value NaN with
--                             one NaN pixel at column 11, row 4
--   interp_plane_ovr_30m.tif  the same pixels, plus internal overviews (2, 4)
--   interp_plane_pip_30m.tif  the same pixels and extent, tagged PixelIsPoint
--   interp_spike_30m.tif      0 everywhere and 1000 at column 8, row 8; nodata value
--                             -9999 with -9999 pixels at column 11, row 10 and
--                             column 9, row 11
-- The fifth is geographic, with 1 arc-second pixels on the GRS80 ellipsoid:
--   interp_plane_geo_1s.tif   z = 100 + 8*x + 4*y, with x and y in pixels from the upper
--                             left corner of the raster
--
-- Each case is a point at a known position in pixel coordinates (0,0 is the upper left
-- corner of the raster), converted to longitude and latitude with GDAL. The expected
-- values were computed in Python with numpy from the textbook kernels: bilinear,
-- Catmull-Rom cubic (a = -0.5) and cubic B-spline between pixel centers, with the
-- nodata rule of the server (NaN when the pixel that holds the point is nodata;
-- bilinear and cubic spline over the valid pixels with their weights rescaled; cubic
-- falls back to that bilinear when any of its 16 pixels is nodata or outside the
-- raster, whatever its weight). Wherever every kernel pixel is valid and inside the
-- raster, and for cubic spline next to the -9999 pixels, GDAL 3.13 InterpolateAtPoint
-- gives the same values to 1e-9.
local NAN = 0/0
local sigma = 1.0e-6
local algos = {"NearestNeighbour", "Bilinear", "Cubic", "CubicSpline"}
local cases = {
    -- raster, case, lon, lat, NearestNeighbour, Bilinear, Cubic, CubicSpline
    -- plane at sub-pixel offsets in pixel (7, 7): every interpolation returns the plane
    {"plane", "center", -108.33804220549906, 39.09105713640866, 188.125, 188.125, 188.125, 188.125},
    {"plane", "east25", -108.33795557471777, 39.09105515717116, 188.125, 190.0, 190.0, 190.0},
    {"plane", "ne45", -108.33788169829432, 39.09117509354510, 188.125, 193.1875, 193.1875, 193.1875},
    {"plane", "sw45", -108.33820271216977, 39.09093917903027, 188.125, 183.0625, 183.0625, 183.0625},
    {"plane", "offdiag", -108.33813188386632, 39.09097810235748, 188.125, 185.125, 185.125, 185.125},
    -- within half a pixel of the west edge, then of the east and south edges: the edge pixels are interpolated along the edge; near_west: the cubic kernel leaves the raster, so cubic falls back to bilinear, which returns the plane
    {"plane", "west_edge", -108.34057284300236, 39.09108789733865, 135.625, 135.25, 135.25, 135.9123326468},
    {"plane", "near_west", -108.34022631906470, 39.09107998751874, 143.125, 140.5, 140.5, 140.5576343546},
    {"plane", "se_corner", -108.33521582236462, 39.08874923790039, 218.125, 218.125, 218.125, 217.9863287364},
    -- spike: the kernel weights themselves; CubicSpline smooths, so it is not 1000 at the spike
    {"spike", "center", -108.33770584261697, 39.09077917508132, 1000.0, 1000.0, 1000.0, 444.4444444444},
    {"spike", "east25", -108.33761921219943, 39.09077719560565, 1000.0, 750.0, 867.1875, 407.9861111111},
    {"spike", "neighbor", -108.33746429357335, 39.09074662799276, 0.0, 270.0, 282.69675, 228.8035277778},
    {"spike", "diag", -108.33795450332732, 39.09062269083729, 0.0, 120.0, 122.748, 144.3731111111},
    -- finite nodata (-9999): in the nodata pixel; the bilinear kernel holds it; cubic_nd: only the 4x4 holds it and the spike, so Cubic falls back to Bilinear (0) and CubicSpline rescales its weights (GDAL InterpolateAtPoint, which also rescales, gives the same CubicSpline value and -5.3 for Cubic); center_nd: at an exact pixel center next to a nodata pixel, Cubic gives the same value as its Bilinear fallback and CubicSpline rescales; line_x: on the column-8 center line with a nodata pixel in the adjacent column of the 4x4 at a weight proportional to the distance from the line, Cubic falls back to Bilinear (GDAL Cubic gives -64); line_x_off and line_x_west, 1e-7 pixel east and west of the line, use the two different windows and give the same value, because the nodata pixel is in both; row8_north and row8_south, 1e-7 pixel either side of the row-8 center line: the nodata pixel at col 11, row 10 is in the outer row of the south 4x4 only, where its weight goes to zero at the line, so Cubic is cubic (-40.5) to the north and falls back to Bilinear (0) to the south; Bilinear and CubicSpline do not change across the line
    {"spike", "nd_pixel", -108.33668660605558, 39.09021532955766, NAN, NAN, NAN, NAN},
    {"spike", "nd_touch", -108.33644302656693, 39.09023678918482, 0.0, 0.0, 0.0, 0.0},
    {"spike", "cubic_nd", -108.33712488579451, 39.09054967827818, 0.0, 0.0, 0.0, 1.2782355169},
    {"spike", "center_nd", -108.33736948237211, 39.09050121286224, 0.0, 0.0, 0.0, 27.7777777778},
    {"spike", "line_x", -108.33771803466723, 39.09045512227178, 0.0, 0.0, 0.0, 56.9015336741},
    {"spike", "line_x_off", -108.33771803463257, 39.09045512227100, 0.0, 0.0, 0.0, 56.9015336779},
    {"spike", "line_x_west", -108.33771803470189, 39.09045512227258, 0.0, 0.0, 0.0, 56.9015336704},
    {"spike", "row8_north", -108.33732466884256, 39.09077046493454, 0.0, 0.0, -40.5, 81.0},
    {"spike", "row8_south", -108.33732466884459, 39.09077046488053, 0.0, 0.0, 0.0, 81.0},
    -- NaN nodata: in the NaN pixel; the bilinear kernel holds it next to valid pixels, so the result proves the weights are rescaled; nan_cubic and nan_spline: only the 4x4 holds it, so Cubic falls back to Bilinear (the plane) and CubicSpline rescales over the 15 valid pixels (close to, but not on, the plane)
    {"plane", "nan_pixel", -108.33662562075897, 39.09183559209961, NAN, NAN, NAN, NAN},
    {"plane", "nan_touch", -108.33635043269408, 39.09177524610956, 236.875, 235.625, 235.625, 235.7639477829},
    {"plane", "nan_touch2", -108.33652877828077, 39.09164418511789, 225.625, 228.9003164557, 228.9003164557, 228.9030190775},
    {"plane", "nan_cubic", -108.33600390658282, 39.09176732362484, 244.375, 242.125, 242.125, 242.1357303564},
    {"plane", "nan_spline", -108.33639423422665, 39.09153299899914, 233.125, 230.5, 230.5, 230.5496921197},
    {"plane", "far1", -108.33882791527469, 39.09045344916621, 165.625, 163.0, 163.0, 163.0},
    {"plane", "far2", -108.33727512850378, 39.08978282482736, 184.375, 188.3125, 188.3125, 188.3125},
    -- geographic raster: every interpolation returns the plane; west_edge: within half a pixel of the west edge, where the edge pixels are interpolated along the edge
    {"geo", "center", -108.33791666666667, 39.09236111111112, 190.0, 190.0, 190.0, 190.0},
    {"geo", "east25", -108.33784722222222, 39.09236111111112, 190.0, 192.0, 192.0, 192.0},
    {"geo", "ne45", -108.33779166666667, 39.09248611111111, 190.0, 191.8, 191.8, 191.8},
    {"geo", "offdiag", -108.33798611111112, 39.09227777777778, 190.0, 189.2, 189.2, 189.2},
    {"geo", "west_edge", -108.33994444444444, 39.09233333333334, 134.0, 134.4, 134.4, 135.1064881565},
}

-- Window resampling (a radius greater than 0, and Lanczos, Average, Mode and Gauss at
-- any radius) is not changed by point interpolation. These values pin the current
-- GDAL 3.13 RasterIO resampling of the window, including its known kernel offset for
-- Gauss. They are the values the server returned for the same requests before point
-- interpolation was added (upstream main 814d05d9b and 0486db6b5), on the files without overviews.
local pinSigma = 1.0e-4
local pins = {
    -- raster, case, algorithm, radius, value
    {"spike", "center", "Bilinear", 30, 111.1111145020},
    {"spike", "center", "Bilinear", 50, 40.0000000000},
    {"spike", "center", "Cubic", 30, 111.1111145020},
    {"spike", "center", "Cubic", 50, 38.7500762939},
    {"spike", "center", "CubicSpline", 30, 49.3827171326},
    {"spike", "center", "CubicSpline", 50, 17.8729724884},
    {"spike", "center", "Lanczos", 0, 16.0824775696},
    {"spike", "center", "Lanczos", 30, 112.7168350220},
    {"spike", "center", "Lanczos", 50, 39.2996902466},
    {"spike", "center", "Average", 0, 21.2765960693},
    {"spike", "center", "Average", 30, 111.1111145020},
    {"spike", "center", "Average", 50, 40.0000000000},
    {"spike", "center", "Mode", 0, 0.0000000000},
    {"spike", "center", "Mode", 30, 0.0000000000},
    {"spike", "center", "Mode", 50, 0.0000000000},
    {"spike", "center", "Gauss", 0, 57.9001544004},
    {"spike", "center", "Gauss", 30, 65.0406504065},
    {"spike", "center", "Gauss", 50, 57.9001544004},
    {"spike", "neighbor", "Bilinear", 30, 74.0740737915},
    {"spike", "neighbor", "Bilinear", 50, 32.0000000000},
    {"spike", "neighbor", "Cubic", 30, 86.4197540283},
    {"spike", "neighbor", "Cubic", 50, 34.9547424316},
    {"spike", "neighbor", "CubicSpline", 30, 42.5240058899},
    {"spike", "neighbor", "CubicSpline", 50, 17.0261974335},
    {"spike", "neighbor", "Lanczos", 0, 15.7703790665},
    {"spike", "neighbor", "Lanczos", 30, 92.2976074219},
    {"spike", "neighbor", "Lanczos", 50, 35.8269157410},
    {"spike", "neighbor", "Average", 0, 21.2765960693},
    {"spike", "neighbor", "Average", 30, 111.1111145020},
    {"spike", "neighbor", "Average", 50, 41.6666679382},
    {"spike", "neighbor", "Mode", 0, 0.0000000000},
    {"spike", "neighbor", "Mode", 30, 0.0000000000},
    {"spike", "neighbor", "Mode", 50, 0.0000000000},
    {"spike", "neighbor", "Gauss", 0, 23.8032266596},
    {"spike", "neighbor", "Gauss", 30, 16.9491525424},
    {"spike", "neighbor", "Gauss", 50, 23.8032266596},
    {"plane", "nan_touch", "Bilinear", 30, 237.5892791748},
    {"plane", "nan_touch", "Bilinear", 50, 235.8750000000},
    {"plane", "nan_touch", "Cubic", 30, 239.2149353027},
    {"plane", "nan_touch", "Cubic", 50, 239.3715362549},
    {"plane", "nan_touch", "CubicSpline", 30, 236.6276855469},
    {"plane", "nan_touch", "CubicSpline", 50, 230.7897186279},
    {"plane", "nan_touch", "Lanczos", 0, 236.8750000000},
    {"plane", "nan_touch", "Lanczos", 30, 239.8119201660},
    {"plane", "nan_touch", "Lanczos", 50, 241.6592254639},
    {"plane", "nan_touch", "Average", 0, 236.8750000000},
    {"plane", "nan_touch", "Average", 30, 237.8125000000},
    {"plane", "nan_touch", "Average", 50, 237.1875000000},
    {"plane", "nan_touch", "Mode", 0, 236.8750000000},
    {"plane", "nan_touch", "Mode", 30, 233.1250000000},
    {"plane", "nan_touch", "Mode", 50, 236.8750000000},
    {"plane", "nan_touch", "Gauss", 0, 236.8750000000},
    {"plane", "nan_touch", "Gauss", 30, 240.8035714286},
    {"plane", "nan_touch", "Gauss", 50, 240.5165525114},
    {"plane", "far1", "Bilinear", 30, 165.6250000000},
    {"plane", "far1", "Bilinear", 50, 165.6250000000},
    {"plane", "far1", "Cubic", 30, 165.6250000000},
    {"plane", "far1", "Cubic", 50, 162.8291931152},
    {"plane", "far1", "CubicSpline", 30, 165.6250000000},
    {"plane", "far1", "CubicSpline", 50, 167.1907043457},
    {"plane", "far1", "Lanczos", 0, 161.9794921875},
    {"plane", "far1", "Lanczos", 30, 166.8419494629},
    {"plane", "far1", "Lanczos", 50, 159.4450531006},
    {"plane", "far1", "Average", 0, 165.6250000000},
    {"plane", "far1", "Average", 30, 165.6250000000},
    {"plane", "far1", "Average", 50, 165.6250000000},
    {"plane", "far1", "Mode", 0, 154.3750000000},
    {"plane", "far1", "Mode", 30, 161.8750000000},
    {"plane", "far1", "Mode", 50, 158.1250000000},
    {"plane", "far1", "Gauss", 0, 169.3750000000},
    {"plane", "far1", "Gauss", 30, 169.3750000000},
    {"plane", "far1", "Gauss", 50, 169.3750000000},
}

local function load(name)
    local f = io.open(dirpath.."../data/"..name, "rb")
    assert(f, name)
    local data = base64.encode(f:read("*a"))
    f:close()
    return data
end
local rasters = {
    plane = load("interp_plane_30m.tif"),
    ovr   = load("interp_plane_ovr_30m.tif"),
    pip   = load("interp_plane_pip_30m.tif"),
    geo   = load("interp_plane_geo_1s.tif"),
    spike = load("interp_spike_30m.tif"),
}

-- one raster object per raster and sampling setup
local robjs = {}
local function sample(raster, lon, lat, algo, radius, elevation)
    local key = string.format("%s/%s/%d/%s", raster, algo, radius, tostring(elevation))
    if not robjs[key] then
        local samples = {algorithm = algo, radius = radius}
        if elevation then samples.elevation_bands = {"1"} else samples.bands = {"1"} end
        robjs[key] = geo.userraster({data = rasters[raster], length = string.len(rasters[raster]), date = 0, samples = samples})
    end
    local tbl, err = robjs[key]:sample(lon, lat, 0)
    if tbl == nil or tbl[1] == nil then return nil, err end
    return tbl[1]["value"], err
end

local function same(a, b, tol)
    if a ~= a or b ~= b then return (a ~= a) and (b ~= b) end
    return math.abs(a - b) <= tol
end

-- Self Test --

runner.unittest("Interpolation at the point", function()
    for _, c in ipairs(cases) do
        for i, algo in ipairs(algos) do
            local expected = c[4 + i]
            local value = sample(c[1], c[3], c[4], algo, 0, true)
            runner.assert(value ~= nil and same(value, expected, sigma),
                string.format("%s %s %s: value = %s, expected = %s", c[1], c[2], algo, tostring(value), tostring(expected)))
        end
    end
end)

runner.unittest("Interpolation does not use overviews", function()
    -- interpolation on the copy with overviews returns what it returns without them
    for _, c in ipairs(cases) do
        if c[1] == "plane" then
            for _, algo in ipairs({"Bilinear", "Cubic", "CubicSpline"}) do
                local expected = sample("plane", c[3], c[4], algo, 0, true)
                local value = sample("ovr", c[3], c[4], algo, 0, true)
                runner.assert(value ~= nil and expected ~= nil and same(value, expected, sigma),
                    string.format("%s %s: with overviews = %s, without = %s", c[2], algo, tostring(value), tostring(expected)))
            end
        end
    end
end)

runner.unittest("PixelIsPoint file gives the same values", function()
    -- GDAL places the geotransform of a PixelIsPoint file half a pixel up and to the left of the
    -- tie point, so the file holds the same pixels at the same places as the PixelIsArea file
    for _, c in ipairs(cases) do
        if c[1] == "plane" then
            for _, algo in ipairs(algos) do
                local expected = sample("plane", c[3], c[4], algo, 0, true)
                local value = sample("pip", c[3], c[4], algo, 0, true)
                runner.assert(value ~= nil and expected ~= nil and same(value, expected, sigma),
                    string.format("%s %s: PixelIsPoint = %s, PixelIsArea = %s", c[2], algo, tostring(value), tostring(expected)))
            end
        end
    end
end)

runner.unittest("Window resampling unchanged", function()
    local where = {}
    for _, c in ipairs(cases) do where[c[1]..c[2]] = c end
    for _, p in ipairs(pins) do
        local c = where[p[1]..p[2]]
        local value = sample(p[1], c[3], c[4], p[3], p[4], true)
        runner.assert(value ~= nil and same(value, p[5], pinSigma),
            string.format("%s %s %s radius %d: value = %s, expected = %s", p[1], p[2], p[3], p[4], tostring(value), tostring(p[5])))
    end
end)

runner.unittest("Non-elevation band returns the pixel", function()
    -- a band that is not an elevation band returns the pixel that holds the point, whatever the algorithm
    for _, c in ipairs(cases) do
        if c[1] == "spike" then
            for _, algo in ipairs({"Bilinear", "Cubic", "CubicSpline", "Average"}) do
                for _, radius in ipairs({0, 30}) do
                    local value = sample("spike", c[3], c[4], algo, radius, false)
                    runner.assert(value ~= nil and same(value, c[5], sigma),
                        string.format("%s %s radius %d, not elevation: value = %s, expected = %s", c[2], algo, radius, tostring(value), tostring(c[5])))
                end
            end
        end
    end
end)

-- Report Results --

runner.report()
