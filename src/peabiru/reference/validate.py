"""Checks of the reference layers, run at the end of each reference command.

Each check reads what the command wrote and returns the failures, one
sentence each; an empty list means the layer passed. The command prints
every failure and exits with a non-zero code, so nothing is hidden.

- GeoSampa: 32 subprefectures and 96 districts (counted on the WFS on
  2026-12-17), each district in exactly one subprefecture by code and by
  geometry, and a city boundary with no holes.
- GTFS: no shape with zero length or longer than 100 km.

The expected counts are module constants, read when a check runs, so tests
on the mini layers can replace them.
"""

import math
import pathlib

import geopandas as gpd
import numpy as np
import shapely

from peabiru.reference import geosampa
from peabiru.reference import gtfs

EXPECTED_SUBPREFECTURES = 32
EXPECTED_DISTRICTS = 96

# Key from a district to its subprefecture, present in both GeoSampa layers.
SUBPREFECTURE_KEY = "cd_identificador_subprefeitura"
DISTRICT_NAME = "nm_distrito_municipal"

# Share of a district's area that must lie in one subprefecture for the
# district to count as inside it. The layers do not share edges exactly:
# on 2026-12-17 the worst district had 99.997% of its area in its own
# subprefecture. A district split between two would sit near 50%.
DISTRICT_MIN_SHARE = 0.99

MAX_SHAPE_LENGTH_M = 100_000.0


def check_districts(
    subprefectures: gpd.GeoDataFrame,
    districts: gpd.GeoDataFrame,
    expected_subprefectures: int | None = None,
    expected_districts: int | None = None,
) -> list[str]:
    """Checks the counts and that each district is in one subprefecture.

    A district is in a subprefecture when at least ``DISTRICT_MIN_SHARE`` of
    its area lies there, which tolerates the slivers between the layers.
    That subprefecture must also be the one named by the district's code.

    Args:
        subprefectures: the ``subprefeitura`` layer.
        districts: the ``distrito_municipal`` layer.
        expected_subprefectures: defaults to ``EXPECTED_SUBPREFECTURES``.
        expected_districts: defaults to ``EXPECTED_DISTRICTS``.

    Returns:
        The failures, one sentence each.
    """
    if expected_subprefectures is None:
        expected_subprefectures = EXPECTED_SUBPREFECTURES
    if expected_districts is None:
        expected_districts = EXPECTED_DISTRICTS
    failures = []
    if len(subprefectures) != expected_subprefectures:
        failures.append(
            f"{len(subprefectures)} subprefectures, "
            f"expected {expected_subprefectures}"
        )
    if len(districts) != expected_districts:
        failures.append(
            f"{len(districts)} districts, expected {expected_districts}"
        )

    codes = subprefectures[SUBPREFECTURE_KEY].to_numpy()
    overlap = shapely.area(
        shapely.intersection(
            districts.geometry.to_numpy()[:, None],
            subprefectures.geometry.to_numpy()[None, :],
        )
    )
    share = overlap / districts.geometry.area.to_numpy()[:, None]
    for i, district in enumerate(districts.itertuples(index=False)):
        name = getattr(district, DISTRICT_NAME)
        code = getattr(district, SUBPREFECTURE_KEY)
        if code not in codes:
            failures.append(
                f"district {name} has subprefecture code {code}, "
                "not in subprefectures"
            )
            continue
        best = int(np.argmax(share[i]))
        if share[i, best] < DISTRICT_MIN_SHARE:
            failures.append(
                f"district {name} is in no single subprefecture "
                f"(at most {share[i, best]:.1%} of its area in one)"
            )
        elif codes[best] != code:
            failures.append(
                f"district {name} has subprefecture code {code} "
                f"but lies in subprefecture {codes[best]}"
            )
    return failures


def check_city_boundary(boundary: gpd.GeoDataFrame) -> list[str]:
    """Checks that the city boundary is one row with no holes.

    São Paulo has no enclave, so any hole left after ``city_boundary``
    fills the gaps between subprefectures is a problem in the source.
    """
    if len(boundary) != 1:
        return [f"city boundary has {len(boundary)} rows, expected 1"]
    geometry = boundary.geometry.iloc[0]
    parts = getattr(geometry, "geoms", [geometry])
    holes = [shapely.Polygon(ring) for part in parts for ring in part.interiors]
    if not holes:
        return []
    largest = max(hole.area for hole in holes)
    plural = "hole" if len(holes) == 1 else "holes"
    return [
        f"city boundary has {len(holes)} {plural} (largest {largest:.0f} m²)"
    ]


def check_shapes(
    shapes: gpd.GeoDataFrame, max_length_m: float | None = None
) -> list[str]:
    """Lists shapes with zero length or longer than ``MAX_SHAPE_LENGTH_M``."""
    if max_length_m is None:
        max_length_m = MAX_SHAPE_LENGTH_M
    failures = []
    for shape in shapes.itertuples(index=False):
        length = shape.length_m
        if math.isnan(length) or length <= 0:
            failures.append(f"shape {shape.shape_id} has length {length:.0f} m")
        elif length > max_length_m:
            failures.append(
                f"shape {shape.shape_id} is {length:.0f} m long, "
                f"over {max_length_m:.0f} m"
            )
    return failures


def check_geosampa_output(out_dir: pathlib.Path) -> list[str]:
    """Runs the GeoSampa checks on the files written in ``out_dir``."""
    subprefectures = gpd.read_parquet(out_dir / geosampa.SUBPREFECTURES_FILE)
    districts = gpd.read_parquet(out_dir / geosampa.DISTRICTS_FILE)
    boundary = gpd.read_parquet(out_dir / geosampa.CITY_BOUNDARY_FILE)
    return check_districts(subprefectures, districts) + check_city_boundary(
        boundary
    )


def check_gtfs_output(out_dir: pathlib.Path) -> list[str]:
    """Runs the GTFS checks on the files written in ``out_dir``."""
    return check_shapes(gpd.read_parquet(out_dir / gtfs.SHAPES_FILE))
