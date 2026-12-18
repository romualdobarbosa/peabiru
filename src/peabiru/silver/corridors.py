"""Stretches of each route direction that run along a bus corridor.

The stretches are found once per route direction, and a reading takes the
corridor of the stretch at its distance along the route. This way a route that
only crosses a corridor never gets it, even for the readings taken right at
the crossing.

Which corridors count. Only the ones in operation and of SPTrans origin. The
GeoSampa layer splits a corridor into several features, such as the two
streets of a one-way pair. ``corridor_id`` is ``cd_identificador_original``,
the code those features share, so a stretch does not break where one feature
ends and the next begins.

What a stretch is. The places of the shape within ``CORRIDOR_MAX_DISTANCE_M``
of one corridor, joined over gaps of up to ``CORRIDOR_MAX_GAP_M``, when they
span at least ``CORRIDOR_MIN_OVERLAP_M`` from end to end, gaps included. The
distances are exact, not sampled along the shape.

Two corridors at once. It happens where corridors meet or share a street. Each
place of a shape has at most one corridor: the one with the longest stretch
there, and the lowest ``corridor_id`` in a tie. The other stretch keeps only
what is left of it, which may be shorter than the minimum, because the whole
of it did run along the corridor. Choosing by the longest stretch, and not by
the nearest corridor, avoids switching back and forth between two lines drawn
a few meters apart.
"""

import geopandas as gpd
import numpy as np
import pandas as pd
import shapely

from peabiru.silver import settings

# Columns of the GeoSampa corridor layer, and the values that count.
CORRIDOR_CODE = "cd_identificador_original"
_FEATURE_CODE = "cd_identificador"
_STATUS = "dc_tipo_status_corredor_onibus"
_IN_OPERATION = "Em Operação"
_ORIGIN = "nm_origem"
_SPTRANS = "SPtrans"

# Segments per quarter of circle at the ends and bends of the area around a
# corridor. The area is at most 1 cm short of the real distance.
_QUAD_SEGS = 32

# Lengths closer than this are a tie, so that rounding does not pick a winner.
_TIE_DECIMALS = 3

_COLUMNS = {
    "route_id": "str",
    "direction_id": "int64",
    "from_m": "float64",
    "to_m": "float64",
    "corridor_id": "int64",
}


def usable_corridors(corridors: gpd.GeoDataFrame) -> gpd.GeoDataFrame:
    """Selects the features of corridors in operation, of SPTrans origin.

    Args:
        corridors: The ``corridors.parquet`` layer.

    Returns:
        The rows that count, in the order of their feature code.

    Raises:
        ValueError: If none is left, which means that GeoSampa changed the
            values and not that the city has no corridors.
    """
    usable = corridors[
        (corridors[_STATUS] == _IN_OPERATION) & (corridors[_ORIGIN] == _SPTRANS)
    ]
    if usable.empty:
        raise ValueError(
            f"no corridor has {_STATUS} {_IN_OPERATION!r} and "
            f"{_ORIGIN} {_SPTRANS!r}"
        )
    return usable.sort_values(_FEATURE_CODE)


def find_stretches(
    route_directions: gpd.GeoDataFrame, corridors: gpd.GeoDataFrame
) -> pd.DataFrame:
    """Finds where each route direction runs along a corridor.

    Args:
        route_directions: The route directions of ``split.split_routes``, with
            ``route_id``, ``direction_id`` and the line, in EPSG:31983.
        corridors: The ``corridors.parquet`` layer.

    Returns:
        One row per stretch, sorted by route direction and ``from_m``:
        ``route_id``, ``direction_id``, ``from_m`` and ``to_m`` (distances
        along the route) and ``corridor_id``. The stretches of a route
        direction never overlap, but one may begin where another ends. A route
        direction that runs along no corridor has no rows.

    Raises:
        ValueError: If the layer has no corridor that counts.
    """
    usable = usable_corridors(corridors)
    route_directions = route_directions.sort_values(
        ["route_id", "direction_id"], ignore_index=True
    )
    near = _near_pieces(route_directions.geometry.to_numpy(), usable)
    stretches = _without_overlap(_join_pieces(near))
    keys = route_directions[["route_id", "direction_id"]].iloc[
        stretches["line"]
    ]
    return pd.concat(
        [keys.reset_index(drop=True), stretches.drop(columns="line")], axis=1
    ).astype(_COLUMNS)


def assign_corridors(
    readings: pd.DataFrame, stretches: pd.DataFrame
) -> pd.DataFrame:
    """Adds to each reading the corridor it is running along.

    Args:
        readings: Readings with ``route_id``, ``direction_id`` and
            ``distance_along_m``, which may be missing.
        stretches: What ``find_stretches`` returned.

    Returns:
        A copy of ``readings``, with the same rows, order and index, plus
        ``corridor_id`` (Int64): missing outside the corridors and for the
        readings without distance along route. Both ends belong to a stretch,
        and where two stretches meet the second one wins.
    """
    keys = ["route_id", "direction_id"]
    wanted = readings[[*keys, "distance_along_m"]].reset_index(drop=True)
    wanted = wanted.dropna(subset="distance_along_m")
    wanted["row"] = wanted.index
    # The last stretch that begins at or before each reading.
    found = pd.merge_asof(
        wanted.sort_values("distance_along_m"),
        stretches.sort_values("from_m"),
        left_on="distance_along_m",
        right_on="from_m",
        by=keys,
    )
    found = found[found["distance_along_m"] <= found["to_m"]]
    corridor = pd.Series(pd.NA, index=range(len(readings)), dtype="Int64")
    corridor.iloc[found["row"]] = found["corridor_id"].astype("Int64").array
    return readings.assign(corridor_id=corridor.array)


def _near_pieces(
    lines: np.ndarray, corridors: gpd.GeoDataFrame
) -> pd.DataFrame:
    """Finds the pieces of each line that are near each corridor.

    It works on the segments of the lines, not on whole lines: intersecting a
    line that passes twice on the same street would merge the two passages.

    Returns:
        ``line`` (position in ``lines``), ``corridor_id``, ``from_m`` and
        ``to_m``. A piece never goes past the segment it is in.
    """
    coords, line = shapely.get_coordinates(lines, return_index=True)
    length = np.hypot(*np.diff(coords, axis=0).T)
    # There is no segment between the end of a line and the start of the next.
    length[line[1:] != line[:-1]] = 0
    end = np.cumsum(length)
    first = np.searchsorted(line, np.arange(len(lines)))
    begins_at = np.concatenate([[0.0], end])[:-1]
    begins_at -= np.concatenate([[0.0], end])[first][line[:-1]]
    real = np.flatnonzero(length > 0)
    segments = shapely.linestrings(
        np.stack([coords[real], coords[real + 1]], axis=1)
    )

    around = corridors.geometry.buffer(
        settings.CORRIDOR_MAX_DISTANCE_M, quad_segs=_QUAD_SEGS
    )
    areas = around.groupby(corridors[CORRIDOR_CODE]).agg(shapely.union_all)
    area, segment = shapely.STRtree(segments).query(
        areas.to_numpy(), predicate="intersects"
    )
    pieces, pair = shapely.get_parts(
        shapely.intersection(segments[segment], areas.to_numpy()[area]),
        return_index=True,
    )
    ends, piece = shapely.get_coordinates(pieces, return_index=True)
    source = real[segment[pair]]
    along = np.hypot(*(ends - coords[source[piece]]).T)
    along = pd.Series(along).groupby(piece)
    return pd.DataFrame(
        {
            "line": line[source],
            "corridor_id": areas.index.to_numpy()[area[pair]],
            "from_m": begins_at[source] + along.min().to_numpy(),
            "to_m": begins_at[source] + along.max().to_numpy(),
        }
    )


def _join_pieces(pieces: pd.DataFrame) -> pd.DataFrame:
    """Joins the pieces over short gaps and drops the short stretches."""
    group = ["line", "corridor_id"]
    pieces = pieces.sort_values([*group, "from_m", "to_m"], ignore_index=True)
    reached = pieces.groupby(group)["to_m"].cummax()
    previous = reached.groupby([pieces[key] for key in group]).shift()
    # The first piece of a group has no previous one, so it is not a gap.
    gap = pieces["from_m"] - previous > settings.CORRIDOR_MAX_GAP_M
    stretches = (
        pieces.groupby([*group, gap.cumsum().rename("stretch")])
        .agg(from_m=("from_m", "min"), to_m=("to_m", "max"))
        .reset_index()
        .drop(columns="stretch")
    )
    length = stretches["to_m"] - stretches["from_m"]
    return stretches[length >= settings.CORRIDOR_MIN_OVERLAP_M]


def _without_overlap(stretches: pd.DataFrame) -> pd.DataFrame:
    """Leaves one corridor at each place, the one with the longest stretch."""
    length = (stretches["to_m"] - stretches["from_m"]).round(_TIE_DECIMALS)
    by_priority = stretches.assign(priority=-length).sort_values(
        ["line", "priority", "corridor_id", "from_m"]
    )
    rows = []
    for line, of_line in by_priority.groupby("line"):
        longer: list[tuple[float, float]] = []
        for stretch in of_line.itertuples():
            start, end = stretch.from_m, stretch.to_m
            # A longer stretch cannot be inside a shorter one, so it only
            # takes an end of it, or all. This holds for the whole stretches,
            # not for what is left of them.
            for other_start, other_end in longer:
                if other_start <= start:
                    start = max(start, other_end)
                else:
                    end = min(end, other_start)
            longer.append((stretch.from_m, stretch.to_m))
            if start < end:
                rows.append((line, start, end, stretch.corridor_id))
    table = pd.DataFrame(
        rows, columns=["line", "from_m", "to_m", "corridor_id"]
    )
    return table.astype({"line": "int64"}).sort_values(
        ["line", "from_m"], ignore_index=True
    )
