local runner = require("test_executive")

-- Requirements --

if (not sys.getcfg("in_cloud") and not runner.isglobal()) then
    return runner.skip()
end

-- Setup --

-- Expected values were computed independently of SlideRule: the raw pixel was
-- read from the source tile with gdallocationinfo (nearest pixel), and the
-- EGM96 geoid height N from the EGM96 grid alone (pyproj EPSG:4979 ->
-- EPSG:4326+5773, no datum shift); expected = raw + N. WGS 84 is taken equal
-- to ITRF2014. The first point (Oregon) guards against PROJ routing the
-- transform through NAD83(2011), which moves it by about 1.4 m. The tolerance
-- covers PROJ version differences in the geoid interpolation.
local elevation_tolerance = 1.0e-3
local sigma = 1.0e-9

-- nominal acquisition time of the tiles (2023-07-01T00:00:00Z, set in utils/index_maker.py) in GPS seconds
local expTime = 1372204818

local path = "/vsis3/climate-and-sustainability/gem-15/"

local points = {
    {lon = -121.5,     lat =  45.5,      tile = "p40_m130/wm122s45"},  -- Oregon, UTM 10N
    {lon =   28.255069, lat = -8.504565, tile = "m10_p20/w28sm9"},     -- southern hemisphere, UTM 35S
    {lon =    6.63,    lat =  46.52,     tile = "p40_p0/w6s46"},       -- Switzerland, UTM 32N
}

-- expected values per asset, one per point
local layers = {
    {asset = "gem15-dsm",     file = "dsm", elevation = true,  values = {1210.9531536102, 1067.7295640277, 545.2137701233}},
    {asset = "gem15-dsm-p5",  file = "dsm", elevation = true,  values = {1203.0937786102, 1062.7560532855, 540.4655096252}},
    {asset = "gem15-dsm-p50", file = "dsm", elevation = true,  values = {1212.0466594696, 1066.2440903949, 546.2265569885}},
    {asset = "gem15-dsm-p95", file = "dsm", elevation = true,  values = {1215.2604045868, 1075.2049058246, 547.0043279846}},
    {asset = "gem15-dsm-std", file = "dsm", elevation = false, values = {   3.4294636250,    4.1757307053,   2.0559954643}},
    {asset = "gem15-dtm",     file = "dtm", elevation = true,  values = {1196.1751995087, 1062.1092026996, 539.2084905823}},
}

-- Self Tests --

for _, layer in ipairs(layers) do
    runner.unittest(string.format("GEM-15 %s sample", layer.asset), function()
        local dem = geo.raster(geo.parms({ asset = layer.asset, algorithm = "NearestNeighbour", radius = 0 }))
        runner.assert(dem ~= nil, "failed to create raster", true)

        for i, p in ipairs(points) do
            local starttime = time.latch()
            local tbl, err = dem:sample(p.lon, p.lat, 0.0)
            local stoptime = time.latch()
            runner.assert(err == 0, string.format("point %d: sampling error %d", i, err))
            runner.assert(tbl ~= nil, string.format("point %d: no samples returned", i), true)
            runner.assert(#tbl == 1, string.format("point %d: received %d samples instead of 1", i, #tbl))

            local expFile = path .. p.tile .. "/" .. layer.file .. "/zall/mosaic.tif"
            local tolerance = layer.elevation and elevation_tolerance or sigma
            for _, v in ipairs(tbl) do
                print(string.format("(%d) %-14s %17.10f  expected %17.10f  diff %.3e  time: %.2f  sample time: %f  %s",
                    i, layer.asset, v["value"], layer.values[i], v["value"] - layer.values[i], v["time"], stoptime - starttime, v["file"]))
                runner.assert(math.abs(v["value"] - layer.values[i]) < tolerance, string.format("point %d: value %f, expected %f", i, v["value"], layer.values[i]))
                runner.assert(v["time"] == expTime, string.format("point %d: time %f, expected %f", i, v["time"], expTime))
                runner.assert(v["file"] == expFile, string.format("point %d: file %s, expected %s", i, v["file"], expFile))
            end
        end
    end)
end

runner.unittest("GEM-15 point with no tile", function()
    -- open ocean, no GEM-15 tile covers this cell
    local dem = geo.raster(geo.parms({ asset = "gem15-dtm", algorithm = "NearestNeighbour", radius = 0 }))
    runner.assert(dem ~= nil, "failed to create raster", true)
    local tbl, err = dem:sample(-149.5, 30.5, 0.0)
    print(string.format("no tile: err %d, samples %d", err, tbl and #tbl or -1))
    runner.assert(err == 0, string.format("expected no sampling error, got %d", err))
    runner.assert(tbl == nil or #tbl == 0, "expected no samples")
end)

-- Creates a raster and reports whether creation failed with the expected log
-- message. geo.raster returns no raster on failure and logs the reason, so the
-- event queue is read and the expected text is matched in each serialized log
-- record.
local function create_fails_with(parms, expected)
    local eventq = msg.subscribe(core.EVENTQ)
    local status, dem = pcall(geo.raster, geo.parms(parms))
    local failed = (not status) or (not dem)
    local found = false
    while not found do
        local rec = eventq:recvstring(1000)
        if rec == nil then break end
        if string.find(rec, expected, 1, true) then found = true end
    end
    print(string.format("create failed: %s, expected message found: %s", tostring(failed), tostring(found)))
    return failed and found
end

runner.unittest("GEM-15 rejects bands parameter", function()
    runner.assert(create_fails_with({ asset = "gem15-dsm", bands = {"2"} },
        "GEM-15 assets do not take a bands parameter"), "expected bands parameter to be rejected")
end)

runner.unittest("GEM-15 rejects elevation_bands parameter", function()
    -- elevation_bands would make the standard deviation layer an elevation band and add the geoid height to it
    runner.assert(create_fails_with({ asset = "gem15-dsm-std", elevation_bands = {"5"} },
        "GEM-15 assets do not take an elevation_bands parameter"), "expected elevation_bands parameter to be rejected")
end)

-- Report Results --

runner.report()
