"""Reads ``trips-HH.bin.gz``, written from the description of the format.

It shares nothing with ``peabiru.replay.binary``: only plain Python and the
docstring of that module, as the browser will do.
"""

import dataclasses
import gzip
import struct
from typing import Any


@dataclasses.dataclass(frozen=True)
class DecodedTrip:
    route_index: int
    seconds: list[int]
    lons: list[float]
    lats: list[float]
    flags: list[int]


def decode(data: bytes, bounds: dict[str, float]) -> list[DecodedTrip]:
    raw = gzip.decompress(data)
    magic, version, header_size, trips, points, gaps = struct.unpack_from(
        "<4sHHIII", raw
    )
    assert magic == b"PBTR"
    assert version == 1
    assert header_size == 20
    position = header_size

    def column(code: str, count: int) -> tuple[Any, ...]:
        nonlocal position
        size = struct.calcsize(f"<{code}")
        assert position % size == 0, "a typed array needs aligned columns"
        values = struct.unpack_from(f"<{count}{code}", raw, position)
        position += size * count
        return values

    starts = column("I", trips + 1)
    first_seconds = column("I", trips)
    long_gaps = dict(
        zip(column("I", gaps), column("I", gaps), strict=True),
    )
    first_x = column("H", trips)
    first_y = column("H", trips)
    routes = column("H", trips)
    d_seconds = column("H", points)
    d_x = column("h", points)
    d_y = column("h", points)
    flags = column("B", points)
    assert position == len(raw)
    assert starts[0] == 0
    assert starts[-1] == points

    west, south = bounds["west"], bounds["south"]
    x_step = (bounds["east"] - west) / 65535
    y_step = (bounds["north"] - south) / 65535
    decoded = []
    for trip in range(trips):
        seconds, x, y = first_seconds[trip], first_x[trip], first_y[trip]
        trip_seconds, lons, lats = [], [], []
        for i in range(starts[trip], starts[trip + 1]):
            seconds += d_seconds[i] + long_gaps.get(i, 0)
            x = (x + d_x[i]) & 0xFFFF
            y = (y + d_y[i]) & 0xFFFF
            trip_seconds.append(seconds)
            lons.append(west + x * x_step)
            lats.append(south + y * y_step)
        decoded.append(
            DecodedTrip(
                routes[trip],
                trip_seconds,
                lons,
                lats,
                list(flags[starts[trip] : starts[trip + 1]]),
            )
        )
    return decoded
