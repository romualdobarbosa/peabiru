"""District and subprefecture of each reading, and how far outside the city.

The city boundary decides whether a reading is inside the city, and every
reading inside gets exactly one district:

- On a border, or where two districts overlap, the lowest district code wins.
  Codes are text, so "10" comes before "2": any fixed order would do.
- The district polygons do not share edges exactly, nor match the boundary,
  so there are gaps between them. A reading in a gap gets the nearest
  district, again the lowest code when there is a tie.

A reading outside the city has no district. It is still valid up to
``settings.OUTSIDE_CITY_M`` from the boundary, because some routes do leave
the city; ``is_outside_city`` marks the ones past that.
"""

import geopandas as gpd
import numpy as np
import pandas as pd
import shapely

from peabiru.silver import settings

# Columns of the GeoSampa district layer. The code of the district is the
# official one, 1 to 96; ``cd_identificador_distrito`` is only a feature id.
DISTRICT_CODE = "cd_distrito_municipal"
SUBPREFECTURE_CODE = "cd_identificador_subprefeitura"

_NO_DISTRICT = -1


def assign_districts(
    readings: pd.DataFrame,
    districts: gpd.GeoDataFrame,
    boundary: gpd.GeoDataFrame,
) -> pd.DataFrame:
    """Adds the district, the subprefecture and the distance outside the city.

    Args:
        readings: Readings with ``x`` and ``y`` in EPSG:31983, such as a part
            from ``stage.read_part``.
        districts: The ``districts.parquet`` layer.
        boundary: The ``city_boundary.parquet`` layer, a single row.

    Returns:
        A copy of ``readings``, with the same rows, order and index, plus:

        - ``district_id`` (str): missing outside the city.
        - ``subprefecture_id`` (Int64): missing outside the city.
        - ``distance_outside_city_m`` (float64): 0 inside the city and on its
          border.
    """
    # With the districts in code order, the lowest position is the lowest
    # code, whatever the order of the layer.
    districts = districts.sort_values(DISTRICT_CODE)
    points = shapely.points(readings["x"], readings["y"])

    distance = _distance_outside(points, boundary.geometry.item())
    position = _district_positions(points, districts.geometry.to_numpy())
    inside = distance == 0
    position[~inside] = _NO_DISTRICT
    gap = np.flatnonzero(inside & (position == _NO_DISTRICT))
    position[gap] = _nearest_positions(
        points[gap], districts.geometry.to_numpy()
    )

    codes = districts[DISTRICT_CODE].astype("str").array
    subprefectures = districts[SUBPREFECTURE_CODE].astype("Int64").array
    return readings.assign(
        district_id=codes.take(position, allow_fill=True),
        subprefecture_id=subprefectures.take(position, allow_fill=True),
        distance_outside_city_m=distance,
    )


def is_outside_city(readings: pd.DataFrame) -> pd.Series:
    """Marks the readings to quarantine as ``outside_city``.

    Args:
        readings: What ``assign_districts`` returned.

    Returns:
        True where the reading is more than ``settings.OUTSIDE_CITY_M`` from
        the city, or where its position could not be projected.
    """
    return ~(readings["distance_outside_city_m"] <= settings.OUTSIDE_CITY_M)


def _distance_outside(points: np.ndarray, city: shapely.Geometry) -> np.ndarray:
    """Distance from each point to the city, 0 for the ones inside."""
    # Measuring is slow on a boundary with thousands of vertices, and most
    # readings are inside, so only the others are measured.
    shapely.prepare(city)
    outside = ~shapely.intersects(city, points)
    distance = np.zeros(len(points))
    # A point at infinity gets NaN, which ``is_outside_city`` handles.
    with np.errstate(invalid="ignore"):
        distance[outside] = shapely.distance(city, points[outside])
    return distance


def _district_positions(points: np.ndarray, polygons: np.ndarray) -> np.ndarray:
    """Position of the first polygon that has each point, or -1."""
    # The tree holds the points, not the polygons, because ``query`` prepares
    # its input: 96 polygons tested against many points each.
    polygon, point = shapely.STRtree(points).query(
        polygons, predicate="intersects"
    )
    return _lowest(point, polygon, len(points))


def _nearest_positions(points: np.ndarray, polygons: np.ndarray) -> np.ndarray:
    """Position of the polygon nearest to each point, the first in a tie."""
    point, polygon = shapely.STRtree(polygons).query_nearest(points)
    return _lowest(point, polygon, len(points))


def _lowest(
    point: np.ndarray, polygon: np.ndarray, point_count: int
) -> np.ndarray:
    """Lowest polygon paired with each point, or -1 if it has no pair."""
    lowest = np.full(point_count, np.iinfo(np.int64).max)
    np.minimum.at(lowest, point, polygon)
    lowest[lowest == np.iinfo(np.int64).max] = _NO_DISTRICT
    return lowest
