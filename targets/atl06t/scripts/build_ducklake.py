#
# Builds a frozen DuckLake of the ATL06T tiles: a single read-only DuckDB file holding the location and the file level
# statistics (cell_id and time_ns min/max, and a geometry bounding box) of every tile, the stat tiles as one table per
# stat level, and macros for spatial, temporal, and stat based queries.  It is published next to the tiles, and
# clients attach it read only (the tiles and the DuckLake need AWS credentials that can read the bucket):
#
#   INSTALL geography FROM community; LOAD geography; LOAD spatial;
#   CREATE SECRET (TYPE s3, PROVIDER credential_chain, REGION 'us-west-2');
#   ATTACH 'ducklake:s3://sliderule-public/atl06tv5/atl06t.ducklake' AS atl06t (READ_ONLY);
#   USE atl06t; -- the macros resolve the tables in the current database
#
# The tables:
#   atl06t           every row of every tile (including the current year tiles)
#   atl06s_l{level}  the stat tiles of each stat level, one row per cell of that level
#
# DuckLake skips tiles, and DuckDB skips row groups, from the cell_id and time_ns statistics only, and only for a single
# range per scan (an OR of ranges, or a spatial predicate on the geometry, reads every tile), so the macros turn an area
# into cell_id ranges and generate a UNION ALL with one range per branch; every tile spans the whole mission, so a time
# span alone only skips the current year tiles
#
#   atl06t_covering(wkt)                  cell_id ranges covering an area given as WKT in lon/lat
#   atl06t_cells(cell_ids)                cell_id ranges of a list of s2 cell ids at any level, e.g. from a stat table
#   atl06t_files()                        every tile with its cell_id and time_ns bounds and geometry bounding box
#   atl06t_tiles(ranges, t0, t1)          the tiles holding rows in the ranges and time span (t0, t1 optional), from the catalog only
#   atl06t_sql(ranges, t0, t1, max_ranges) a query, to run with query(), reading the rows in the ranges and time span (t0, t1
#                                         optional), in at most max_ranges (default 64) scans
#
# Examples:
#
#   -- which tiles to read for an area and time span
#   SELECT path FROM atl06t_tiles(atl06t_covering('POLYGON((-50 69, -49 69, -49 70, -50 70, -50 69))'), TIMESTAMP '2020-01-01', TIMESTAMP '2021-01-01');
#
#   -- the data for an area and time span (rows of cells crossing the edge of the area are trimmed by ST_Intersects)
#   SET VARIABLE aoi = 'POLYGON((-50 69, -49 69, -49 70, -50 70, -50 69))';
#   SET VARIABLE q = atl06t_sql(atl06t_covering(getvariable('aoi')), TIMESTAMP '2020-01-01', TIMESTAMP '2021-01-01');
#   SELECT * FROM query(getvariable('q')) WHERE ST_Intersects(geometry, ST_GeomFromText(getvariable('aoi')));
#
#   -- the data for a query on another variable: the stat tables find the cells, then the cells are read
#   SET VARIABLE cells = (SELECT list(cell_id) FROM atl06s_l14 WHERE h_li_max > 3000);
#   SET VARIABLE q = atl06t_sql(atl06t_cells(getvariable('cells')));
#   SELECT * FROM query(getvariable('q')) WHERE h_li > 3000;
#

import os
import argparse
import duckdb
import boto3
from sliderule import s2tile

# #####################################
# Globals
# #####################################

# command line arguments
parser = argparse.ArgumentParser(description="""ATL06T DuckLake Builder""")
parser.add_argument('--bucket',     type=str,               default=s2tile.Atl06t.BUCKET)
parser.add_argument('--prefix',     type=str,               default=s2tile.Atl06t.PREFIX)
parser.add_argument('--source',     type=str,               default=None) # directory holding tiles/ and stats/ (default s3://{bucket}/{prefix})
parser.add_argument('--output',     type=str,               default="/tmp/atl06t.ducklake")
parser.add_argument('--upload',     action='store_true',    default=False) # upload the ducklake to s3://{bucket}/{prefix}/atl06t.ducklake
args = parser.parse_args()

# name of the ducklake file in the bucket
DUCKLAKE_NAME = "atl06t.ducklake"

# files are registered in batches so progress can be reported
BATCH_SIZE = 100

# macros stored in the ducklake; they are created with the ducklake as the current database, and a client calls them
# with it as the current database, so the tables they name resolve to the ducklake's own whatever it is attached as;
# covering cells finer than the level of the cell_id column are replaced by their parent at that level, since a
# cell_id is not inside the range of any of its descendants
MACROS = f"""
CREATE MACRO atl06t_covering(wkt) AS (
    SELECT list(DISTINCT {{'lo': s2_cell_range_min(c)::UBIGINT, 'hi': s2_cell_range_max(c)::UBIGINT}})
    FROM (SELECT CASE WHEN s2_cell_level(c) > {s2tile.Atl06t.SEGMENT_S2_CELL_LEVEL} THEN s2_cell_parent(c, {s2tile.Atl06t.SEGMENT_S2_CELL_LEVEL}) ELSE c END AS c
          FROM (SELECT UNNEST(s2_covering(s2_geogfromtext(wkt))) AS c))
);

CREATE MACRO atl06t_cells(cell_ids) AS
    list_transform(cell_ids, c -> {{'lo': s2_cell_range_min(c::S2_CELL)::UBIGINT, 'hi': s2_cell_range_max(c::S2_CELL)::UBIGINT}});

-- the catalog rounds the bounding box to 6 decimal places, inward as often as not, so it is widened by that much
CREATE MACRO atl06t_files() AS TABLE
    SELECT * FROM query(format($$
        SELECT f.path, f.record_count, f.file_size_bytes,
               max(s.min_value) FILTER (WHERE c.column_name = 'cell_id')::UBIGINT AS cell_min,
               max(s.max_value) FILTER (WHERE c.column_name = 'cell_id')::UBIGINT AS cell_max,
               max(s.min_value) FILTER (WHERE c.column_name = 'time_ns')::TIMESTAMP_NS AS time_min,
               max(s.max_value) FILTER (WHERE c.column_name = 'time_ns')::TIMESTAMP_NS AS time_max,
               max((s.extra_stats::JSON->'bbox'->>'xmin')::DOUBLE) FILTER (WHERE c.column_name = 'geometry') - 1e-6 AS xmin,
               max((s.extra_stats::JSON->'bbox'->>'ymin')::DOUBLE) FILTER (WHERE c.column_name = 'geometry') - 1e-6 AS ymin,
               max((s.extra_stats::JSON->'bbox'->>'xmax')::DOUBLE) FILTER (WHERE c.column_name = 'geometry') + 1e-6 AS xmax,
               max((s.extra_stats::JSON->'bbox'->>'ymax')::DOUBLE) FILTER (WHERE c.column_name = 'geometry') + 1e-6 AS ymax
        FROM __ducklake_metadata_{{0}}.ducklake_data_file f
        JOIN __ducklake_metadata_{{0}}.ducklake_table t ON t.table_id = f.table_id AND t.end_snapshot IS NULL
        JOIN __ducklake_metadata_{{0}}.ducklake_file_column_stats s ON s.data_file_id = f.data_file_id AND s.table_id = f.table_id
        JOIN __ducklake_metadata_{{0}}.ducklake_column c ON c.column_id = s.column_id AND c.table_id = s.table_id AND c.end_snapshot IS NULL
        WHERE t.table_name = 'atl06t' AND f.end_snapshot IS NULL AND c.column_name IN ('cell_id', 'time_ns', 'geometry')
        GROUP BY ALL ORDER BY cell_min
    $$, current_database()));

CREATE MACRO atl06t_tiles(ranges, t0 := TIMESTAMP '-infinity', t1 := TIMESTAMP 'infinity') AS TABLE
    SELECT DISTINCT f.* FROM atl06t_files() f, (SELECT UNNEST(ranges, recursive := true)) r
    WHERE f.cell_min <= r.hi AND f.cell_max >= r.lo AND (t0 IS NULL OR f.time_max >= t0) AND (t1 IS NULL OR f.time_min <= t1)
    ORDER BY f.cell_min;

-- adjacent and overlapping ranges are merged (consecutive leaf cell ids differ by 2); if more than max_ranges remain, the
-- closest are grouped, keeping the largest gaps as splits, since every branch is a separate scan; each branch scans the
-- whole range of its group, which is what prunes tiles and row groups, and keeps only the rows in the group's ranges;
-- no ranges give a query with no rows
CREATE MACRO atl06t_sql(ranges, t0 := TIMESTAMP '-infinity', t1 := TIMESTAMP 'infinity', max_ranges := 64) AS (
    SELECT coalesce(string_agg(format('SELECT * FROM atl06t WHERE cell_id BETWEEN {{}} AND {{}}{{}}{{}}{{}}', lo, hi, exact,
                             CASE WHEN t0 IS NULL OR NOT isfinite(t0) THEN '' ELSE format(' AND time_ns >= ''{{}}''', t0) END,
                             CASE WHEN t1 IS NULL OR NOT isfinite(t1) THEN '' ELSE format(' AND time_ns <= ''{{}}''', t1) END), ' UNION ALL ' ORDER BY lo),
                    'SELECT * FROM atl06t WHERE false')
    FROM (SELECT min(lo) AS lo, max(hi) AS hi,
                 CASE WHEN count(*) = 1 THEN '' ELSE format(' AND ({{}})', string_agg(format('cell_id BETWEEN {{}} AND {{}}', lo, hi), ' OR ' ORDER BY lo)) END AS exact
          FROM (SELECT lo, hi, sum(split) OVER (ORDER BY lo) AS grp FROM (
                    SELECT lo, hi, CASE WHEN gap IS NOT NULL AND row_number() OVER (ORDER BY gap DESC NULLS LAST) < max_ranges THEN 1 ELSE 0 END AS split
                    FROM (SELECT lo, hi, lo::HUGEINT - lag(hi) OVER (ORDER BY lo)::HUGEINT AS gap FROM (
                              SELECT min(lo) AS lo, max(hi) AS hi FROM (
                                  SELECT lo, hi, sum(new_range) OVER (ORDER BY lo, hi) AS grp FROM (
                                      SELECT lo, hi, CASE WHEN lo <= max(hi) OVER (ORDER BY lo, hi ROWS BETWEEN UNBOUNDED PRECEDING AND 1 PRECEDING) + 2 THEN 0 ELSE 1 END AS new_range
                                      FROM (SELECT UNNEST(ranges, recursive := true))))
                              GROUP BY grp))))
          GROUP BY grp)
);
"""

# #####################################
# Functions
# #####################################

# connect to duckdb with the extensions the ducklake and its macros need
def connect(source):
    connection = duckdb.connect()
    connection.sql("INSTALL ducklake; LOAD ducklake; INSTALL spatial; LOAD spatial; INSTALL geography FROM community; LOAD geography;")
    if source.startswith("s3://"):
        connection.sql("INSTALL httpfs; LOAD httpfs;")
        connection.sql(f"CREATE SECRET (TYPE s3, PROVIDER credential_chain, REGION '{s2tile.Atl06t.S3_REGION}')")
    return connection

# list the parquet files in a directory of the source
def list_files(connection, directory):
    return [row[0] for row in connection.sql(f"SELECT file FROM glob('{directory}/*.parquet') ORDER BY file").fetchall()]

# stat level of the cells in a stat tile, from the cell id in its name (ATL06S_S{CELL_ID:016X}.parquet)
def stat_level(filename):
    cell_id = int(os.path.basename(filename)[len("ATL06S_S"):-len(".parquet")], 16)
    return s2tile.cell_level(cell_id) + s2tile.Atl06t.STAT_LEVEL_DELTA

# create a table with the schema of the first file and register every file with it, reading only their footers
def add_table(connection, table, filenames):
    connection.sql(f"CREATE TABLE lake.{table} AS SELECT * FROM read_parquet('{filenames[0]}') LIMIT 0")
    for start in range(0, len(filenames), BATCH_SIZE):
        connection.execute("CALL ducklake_add_data_files('lake', ?, ?)", [table, filenames[start:start + BATCH_SIZE]])
        print(f"{table}: registered {min(start + BATCH_SIZE, len(filenames))} of {len(filenames)} files")

# build the ducklake
def build_ducklake(source, output):
    os.makedirs(os.path.dirname(os.path.abspath(output)), exist_ok=True)
    for filename in (output, f"{output}.wal"):
        if os.path.exists(filename):
            os.remove(filename)
    connection = connect(source)
    connection.sql(f"ATTACH 'ducklake:{output}' AS lake (DATA_PATH '{source}/')")
    # tiles
    tiles = list_files(connection, f"{source}/tiles")
    if len(tiles) == 0:
        raise RuntimeError(f"no tiles found in {source}/tiles")
    add_table(connection, "atl06t", tiles)
    # stat tiles, one table per stat level
    levels = {}
    for filename in list_files(connection, f"{source}/stats"):
        levels.setdefault(stat_level(filename), []).append(filename)
    for level in sorted(levels):
        add_table(connection, f"atl06s_l{level}", levels[level])
    # macros
    connection.sql("USE lake")
    connection.sql(MACROS)
    connection.sql("USE memory")
    connection.sql("DETACH lake") # checkpoints the catalog, so the file is complete without a .wal
    connection.close()

# summarize the ducklake as a client sees it
def summarize(source, output):
    connection = connect(source)
    connection.sql(f"ATTACH 'ducklake:{output}' AS lake (READ_ONLY)")
    connection.sql("USE lake")
    for (table,) in connection.sql("SELECT table_name FROM duckdb_tables() WHERE database_name = 'lake' ORDER BY table_name").fetchall():
        files = connection.sql(f"SELECT count(*) FROM ducklake_list_files('lake', '{table}')").fetchone()[0]
        print(f"{table}: {files} files")
    tiles, rows, time_min, time_max = connection.sql("SELECT count(*), sum(record_count), min(time_min), max(time_max) FROM atl06t_files()").fetchone()
    print(f"atl06t: {tiles} tiles, {rows} rows, {time_min} to {time_max}")
    print(f"{output}: {os.path.getsize(output) / 1e6:.1f} MB")
    connection.close()

# #####################################
# Main
# #####################################

source = (args.source or f"s3://{args.bucket}/{args.prefix}").rstrip("/")
build_ducklake(source, args.output)
summarize(source, args.output)
if args.upload:
    boto3.client("s3").upload_file(args.output, args.bucket, f"{args.prefix}/{DUCKLAKE_NAME}")
    print(f"uploaded to s3://{args.bucket}/{args.prefix}/{DUCKLAKE_NAME}")
