"""The bus corridors that the site draws under the buses.

``reference.json`` is GeoJSON, with one feature per corridor. The corridors are
the ones in ``corridors.parquet`` of the gold, with the id and the name that it
has in ``corridor_speed_hourly``. Subway and train lines are not here:
they come with the tiles of the base map.

Simplified. GeoSampa draws the corridors with a vertex every few meters. The
lines are simplified in EPSG:31983, so the tolerance is in meters, and only
then go back to WGS 84, longitude first as GeoJSON asks. Each
street of a one-way pair stays a line of its own.
"""

import json
import pathlib
from typing import Any

import geopandas as gpd
import shapely

from peabiru.reference import gtfs

TOLERANCE_M = 2.0
"""How far a simplified line may be from the original, in meters.

About half a pixel at zoom 14, where the site begins to show the streets. It
takes 40% of the vertices away; larger values would save only a few kB.
"""

_WGS84 = "EPSG:4326"

# About 10 cm, well below the tolerance.
_DEGREE_DECIMALS = 6


def write_reference(
    corridors_path: pathlib.Path,
    out_path: pathlib.Path,
    tolerance_m: float = TOLERANCE_M,
) -> None:
    """Writes ``reference.json`` from the corridor layer.

    Args:
        corridors_path: The ``corridors.parquet`` of ``peabiru export-gold``.
        out_path: The file to write, in a folder that exists.
        tolerance_m: How far a line may move, in meters.

    Raises:
        ValueError: If the layer has no corridor.
        OSError: If the layer is missing or writing fails.
    """
    layer = gpd.read_parquet(corridors_path)
    text = json.dumps(
        corridor_features(layer, tolerance_m),
        allow_nan=False,
        ensure_ascii=False,
        separators=(",", ":"),
    )
    out_path.write_text(text + "\n", encoding="utf-8")


def corridor_features(
    layer: gpd.GeoDataFrame, tolerance_m: float = TOLERANCE_M
) -> dict[str, Any]:
    """Returns the corridors as a GeoJSON FeatureCollection.

    Args:
        layer: ``corridor_id``, ``corridor_name`` and the lines of each
            corridor, in any CRS.
        tolerance_m: How far a line may move, in meters.

    Returns:
        One feature per corridor, sorted by ``id``, which is the
        ``corridor_id`` of the gold. The only property is ``name``, and the
        geometry is a ``MultiLineString`` in WGS 84.

    Raises:
        ValueError: If the layer has no corridor.
    """
    if layer.empty:
        raise ValueError("the gold has no corridor")
    layer = layer.sort_values("corridor_id")
    in_meters = layer.geometry.to_crs(gtfs.TARGET_CRS)
    lines = in_meters.simplify(tolerance_m).to_crs(_WGS84)
    return {
        "type": "FeatureCollection",
        "features": [
            {
                "type": "Feature",
                "id": int(corridor_id),
                "properties": {"name": name},
                "geometry": {
                    "type": "MultiLineString",
                    "coordinates": _coordinates(line),
                },
            }
            for corridor_id, name, line in zip(
                layer["corridor_id"], layer["corridor_name"], lines, strict=True
            )
        ],
    }


def _coordinates(lines: shapely.Geometry) -> list[list[list[float]]]:
    """Returns the vertices of each line, rounded."""
    return [
        shapely.get_coordinates(part).round(_DEGREE_DECIMALS).tolist()
        for part in shapely.get_parts(lines)
    ]
