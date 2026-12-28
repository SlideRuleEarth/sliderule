import pytest

BEAMS = ["gt1l", "gt1r", "gt2l", "gt2r", "gt3l", "gt3r"]

def test_atl03_geoloc_corr(query):
    data = query("atl03", {"action": "query", "granule": "ATL03_20181014113520_02420106_007_01.h5"})
    assert sorted(data.keys()) == BEAMS
    assert data["gt1l"]["shift_N_m"] == pytest.approx(-3.301828814753521)
    assert data["gt1l"]["shift_E_m"] == pytest.approx(3.4560221299888076)
    assert data["gt1l"]["shift_U_m"] == pytest.approx(0.0011432321694105)
    assert data["gt3r"]["shift_N_m"] == pytest.approx(0.7465178373024755)
    assert data["gt3r"]["shift_E_m"] == pytest.approx(2.3747796196638364)
    assert data["gt3r"]["shift_U_m"] == pytest.approx(-0.0377432204570863)

def test_atl03_geoloc_corr_other_product(query):
    # non-ATL03 granule names are converted to the matching ATL03 granule
    atl03 = query("atl03", {"action": "query", "granule": "ATL03_20181014113520_02420106_007_01.h5"})
    data = query("atl03", {"action": "query", "granule": "ATL06_20181014113520_02420106_007_01.h5"})
    assert data == atl03

def test_atl03_geoloc_corr_other_revision(query):
    # a granule of the same pass at another revision gets the shifts of the revision in the table
    atl03 = query("atl03", {"action": "query", "granule": "ATL03_20181014113520_02420106_007_01.h5"})
    data = query("atl03", {"action": "query", "granule": "ATL06_20181014113520_02420106_007_02.h5"})
    assert data == atl03

def test_atl03_geoloc_corr_other_release(query):
    # the release is part of the match
    data = query("atl03", {"action": "query", "granule": "ATL03_20181014113520_02420106_006_01.h5"})
    assert data == {}

def test_atl03_geoloc_corr_null_shifts_other_revision(query):
    # the revision in the table has no shifts, so another revision of that pass has none either
    data = query("atl03", {"action": "query", "granule": "ATL03_20181014082645_02400106_007_02.h5"})
    assert data == {}

def test_atl03_geoloc_corr_short_name(query):
    data = query("atl03", {"action": "query", "granule": "ATL03_2018"})
    assert data == {}

def test_atl03_geoloc_corr_null_shifts(query):
    data = query("atl03", {"action": "query", "granule": "ATL03_20181014082645_02400106_007_01.h5"})
    assert data == {}

def test_atl03_geoloc_corr_partial_null_shifts(query):
    data = query("atl03", {"action": "query", "granule": "ATL03_20181014203635_02480102_007_01.h5"})
    assert 0 < len(data) < len(BEAMS)
    for beam, shifts in data.items():
        assert beam in BEAMS
        assert None not in shifts.values()

def test_atl03_geoloc_corr_unknown_granule(query):
    data = query("atl03", {"action": "query", "granule": "ATL03_20000101000000_00000000_007_01.h5"})
    assert data == {}

def test_atl03_geoloc_corr_sql_injection(query):
    data = query("atl03", {"action": "query", "granule": "XXXXX' OR TRUE OR granule == '"})
    assert data == {}

def test_atl03_geoloc_corr_sql_injection_full_length(query):
    # long enough to reach the database query
    data = query("atl03", {"action": "query", "granule": "ATL03_20181014113520_0' OR TRUE OR granule == '"})
    assert data == {}
