"""Every reference file is readable by GeoPandas and by DuckDB ``spatial``.

Runs both ``reference`` commands on the fixtures (the mini GTFS zipped, and
a mock WFS serving ``tests/fixtures/geosampa_mini/``), then reads each
``.parquet`` twice: with ``geopandas.read_parquet`` and with DuckDB. DuckDB
must see the same row count and, for the GeoParquet files, a geometry
column it can use, in EPSG:31983.

The ``spatial`` extension is downloaded by ``INSTALL`` the first time and
cached in ``~/.duckdb``. If it is not cached and there is no network, the
tests are skipped with the reason, instead of failing.
"""

import json
import pathlib
import zipfile

import duckdb
import geopandas as gpd
import httpx
import pandas as pd
import pytest
import shapely
import typer.testing

from peabiru import cli
from peabiru.reference import geosampa
from peabiru.reference import validate

FIXTURES = pathlib.Path(__file__).parent.parent / "fixtures"

# File name, and whether it is GeoParquet (has a geometry column).
EXPECTED = {
    "shapes.parquet": True,
    "stops.parquet": True,
    "route_directions.parquet": False,
    "scheduled_headways.parquet": False,
    "corridors.parquet": True,
    "subprefectures.parquet": True,
    "districts.parquet": True,
    "city_boundary.parquet": True,
}

# A measure of the geometries that both libraries compute the same way:
# area of polygons, length of lines, sum of coordinates of points.
DUCKDB_MEASURE = """
    CASE
        WHEN ST_Dimension(geometry) = 2 THEN ST_Area(geometry)
        WHEN ST_Dimension(geometry) = 1 THEN ST_Length(geometry)
        ELSE ST_X(geometry) + ST_Y(geometry)
    END
"""


def _geopandas_measure(frame: gpd.GeoDataFrame) -> float:
    geoms = frame.geometry
    if (geoms.geom_type.str.contains("Polygon")).all():
        return float(geoms.area.sum())
    if (geoms.geom_type.str.contains("LineString")).all():
        return float(geoms.length.sum())
    return float((geoms.x + geoms.y).sum())


def _fake_wfs(request: httpx.Request) -> httpx.Response:
    layer = request.url.params["typeNames"].removeprefix("geoportal:")
    answer = json.loads(
        (FIXTURES / "geosampa_mini" / f"{layer}.json").read_text("utf-8")
    )
    start = int(request.url.params.get("startIndex", 0))
    count = int(request.url.params.get("count", 30000))
    answer["features"] = answer["features"][start : start + count]
    return httpx.Response(200, json=answer)


@pytest.fixture(scope="module")
def con() -> duckdb.DuckDBPyConnection:
    connection = duckdb.connect()
    try:
        connection.execute("LOAD spatial")
    except duckdb.Error:
        try:
            connection.execute("INSTALL spatial")
            connection.execute("LOAD spatial")
        except duckdb.Error as error:
            pytest.skip(f"DuckDB spatial extension unavailable: {error}")
    yield connection
    connection.close()


@pytest.fixture(scope="module")
def out_dir(tmp_path_factory) -> pathlib.Path:
    tmp = tmp_path_factory.mktemp("reference")
    zip_path = tmp / "2026-12-17.zip"
    with zipfile.ZipFile(zip_path, "w") as archive:
        for txt in sorted((FIXTURES / "gtfs_mini").glob("*.txt")):
            archive.writestr(txt.name, txt.read_text(encoding="utf-8"))
    out = tmp / "out"
    runner = typer.testing.CliRunner()
    with pytest.MonkeyPatch.context() as patch:
        patch.setattr(
            geosampa, "DEFAULT_TRANSPORT", httpx.MockTransport(_fake_wfs)
        )
        patch.setattr(validate, "EXPECTED_SUBPREFECTURES", 2)
        patch.setattr(validate, "EXPECTED_DISTRICTS", 3)
        for args in (
            ["reference", "gtfs", str(zip_path)],
            ["reference", "geosampa", "--date", "2026-12-17"],
        ):
            result = runner.invoke(cli.app, [*args, "--out-dir", str(out)])
            assert result.exit_code == 0, result.output
    return out


def test_commands_write_every_expected_file(out_dir):
    written = {path.name for path in out_dir.glob("*.parquet")}
    assert written == set(EXPECTED)


@pytest.mark.parametrize(("name", "has_geometry"), EXPECTED.items())
def test_duckdb_reads_what_geopandas_reads(con, out_dir, name, has_geometry):
    path = str(out_dir / name)
    (rows,) = con.execute(
        "SELECT count(*) FROM read_parquet(?)", [path]
    ).fetchone()

    if not has_geometry:
        assert rows == len(pd.read_parquet(path))
        columns = con.execute(
            "SELECT column_name FROM (DESCRIBE SELECT * FROM read_parquet(?))",
            [path],
        ).fetchall()
        assert ("geometry",) not in columns
        return

    frame = gpd.read_parquet(path)
    assert frame.crs.to_epsg() == 31983
    assert rows == len(frame) > 0

    types, crs, empty, measure = con.execute(
        f"""
        SELECT
            list(DISTINCT ST_GeometryType(geometry)::VARCHAR),
            list(DISTINCT ST_CRS(geometry)),
            count(*) FILTER (WHERE geometry IS NULL OR ST_IsEmpty(geometry)),
            sum({DUCKDB_MEASURE})
        FROM read_parquet(?)
        """,
        [path],
    ).fetchone()
    assert sorted(types) == sorted(
        {kind.upper() for kind in frame.geometry.geom_type}
    )
    assert crs == ["EPSG:31983"]
    assert empty == 0
    assert measure == pytest.approx(_geopandas_measure(frame))


@pytest.mark.parametrize("name", ["shapes.parquet", "subprefectures.parquet"])
def test_duckdb_reads_the_wkb_column(con, out_dir, name):
    """The raw GeoParquet column is WKB that ``ST_GeomFromWKB`` decodes."""
    path = str(out_dir / name)
    con.execute("SET enable_geoparquet_conversion = false")
    try:
        (column_type,) = con.execute(
            "SELECT column_type FROM (DESCRIBE SELECT * FROM read_parquet(?))"
            " WHERE column_name = 'geometry'",
            [path],
        ).fetchone()
        (wkts,) = con.execute(
            "SELECT list(ST_AsText(ST_GeomFromWKB(geometry)))"
            " FROM read_parquet(?)",
            [path],
        ).fetchone()
    finally:
        con.execute("RESET enable_geoparquet_conversion")

    assert column_type == "BLOB"
    expected = list(gpd.read_parquet(path).geometry)
    read = [shapely.from_wkt(wkt) for wkt in wkts]
    assert len(read) == len(expected)
    for geom, exp in zip(read, expected, strict=True):
        assert geom.equals_exact(exp, tolerance=1e-6)
