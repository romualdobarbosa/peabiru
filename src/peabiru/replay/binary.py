"""The binary format of ``trips-HH.bin.gz``, version 1.

The file is gzip. Inside, everything is little-endian and there is no padding:
a header of 20 bytes and then the columns, one after the other. With ``T``
trips, ``P`` points and ``G`` long gaps:

======  ======  =========  ==================================================
Offset  Type    Count      Field
======  ======  =========  ==================================================
0       bytes   4          Magic, ``PBTR`` in ASCII
4       uint16  1          Version, 1
6       uint16  1          Size of this header, 20: where the columns begin
8       uint32  1          ``T``
12      uint32  1          ``P``
16      uint32  1          ``G``
======  ======  =========  ==================================================

=================  ======  =========  =======================================
Column, in order   Type    Count      Content
=================  ======  =========  =======================================
start              uint32  ``T + 1``  First point of each trip; ``P`` at the
                                      end
first_seconds      uint32  ``T``      Time of the first point of each trip
long_gap_point     uint32  ``G``      A point that comes after a long gap
long_gap_seconds   uint32  ``G``      What to add to its ``d_seconds``
first_x            uint16  ``T``      ``x`` of the first point of each trip
first_y            uint16  ``T``      ``y`` of the first point of each trip
route              uint16  ``T``      Position of the route in ``routes.json``
d_seconds          uint16  ``P``      Seconds since the point before
d_x                int16   ``P``      ``x`` minus the one before
d_y                int16   ``P``      ``y`` minus the one before
flags              uint8   ``P``      Bits of the point
=================  ======  =========  =======================================

The columns go from the widest type to the narrowest, so each one begins at a
multiple of its size and the browser can open it as a typed array, in place.

Trips. Trip ``t`` has the points from ``start[t]`` to before ``start[t + 1]``,
never empty. The deltas of its first point are zero, so the same sum works for
every point.

Time. Seconds since ``time_origin`` of the manifest, which is the start of the
window without the fraction of the second. The readings of SPTrans come in
whole seconds, so nothing is lost. The points added along the shape go to the
nearest second, so two points of a trip can have the same one: the bus is then
at the last of them. Do not divide by ``d_seconds`` without looking at it.

Position. ``x`` goes from 0 at the west of the box to 65535 at the east, and
``y`` from 0 at the south to 65535 at the north, in equal steps of degrees:
``lon = west + x * (east - west) / 65535``. The box is in the manifest. The
error is at most half a step.

Overflow. A jump across more than half of the box does not fit in ``d_x``. The
sum is modulo 65536, so nothing is lost: ``x = (x + d_x) & 0xffff``, and the
same for ``y``. A gap of 65536 s or more does not fit in ``d_seconds``, which
then has the remainder; the multiple of 65536 that is missing is in
``long_gap_seconds``. ``G`` is almost always zero.

Points. Most are readings. The others are vertices of the shape between two
readings (``peabiru.replay.shapes``), with the time in proportion to the
distance along the route, and the points at the start and at the end of the
window, for the trips that were already running or go on
(``peabiru.replay.trips.cut_window``). Nothing tells them apart, because the
browser draws all of them the same way.

Flags. Bit 0: at an end of the line. Bit 1: the trail breaks, because the bus
jumped from the point before to this one; the stretch that ends here is not
drawn, and the bus waits at the point before until the time of this one. In
the first point of a trip there is no stretch, and the bit says nothing. The
others are zero.
"""

import dataclasses
import gzip
import struct

import numpy as np

from peabiru.replay import trips as trips_lib

VERSION = 1

_MAGIC = b"PBTR"
_HEADER = struct.Struct("<4sHHIII")
_MAX_STEP = 65_535
_WRAP = 65_536


@dataclasses.dataclass(frozen=True)
class Bounds:
    """A box in WGS 84, in degrees."""

    west: float
    south: float
    east: float
    north: float


SAO_PAULO = Bounds(west=-46.85, south=-24.03, east=-46.34, north=-23.33)
"""The city and the 2 km around it that the silver accepts, rounded out.

A step is 0.8 m from west to east and 1.2 m from south to north.
"""


def encode(trips: trips_lib.Trips, bounds: Bounds) -> bytes:
    """Encodes trips in the format of this module.

    Args:
        trips: The trips, none of them empty.
        bounds: The box of the coordinates.

    Returns:
        The content of the file, already in gzip. The same trips always give
        the same bytes.

    Raises:
        ValueError: If a point is outside the box, or before the one before
            it or the time origin.
    """
    x = _quantize(trips.lons, bounds.west, bounds.east)
    y = _quantize(trips.lats, bounds.south, bounds.north)
    seconds = np.floor(trips.seconds + 0.5).astype(np.int64)
    first = trips.offsets[:-1]
    gaps = _deltas(seconds, first)
    if (gaps < 0).any() or (seconds < 0).any():
        raise ValueError("a trip goes back in time")
    long_gaps = np.flatnonzero(gaps >= _WRAP)

    columns = [
        (trips.offsets, "<u4"),
        (seconds[first], "<u4"),
        (long_gaps, "<u4"),
        (gaps[long_gaps] // _WRAP * _WRAP, "<u4"),
        (x[first], "<u2"),
        (y[first], "<u2"),
        (trips.route_index, "<u2"),
        (gaps % _WRAP, "<u2"),
        # The same 16 bits, that the reader takes as a number with a sign.
        (_deltas(x, first) % _WRAP, "<u2"),
        (_deltas(y, first) % _WRAP, "<u2"),
        (trips.flags, "u1"),
    ]
    header = _HEADER.pack(
        _MAGIC,
        VERSION,
        _HEADER.size,
        len(first),
        len(seconds),
        len(long_gaps),
    )
    body = b"".join(_pack(values, kind) for values, kind in columns)
    # Without the date, which would change the bytes at every run.
    return gzip.compress(header + body, mtime=0)


def _quantize(degrees: np.ndarray, low: float, high: float) -> np.ndarray:
    """Returns the nearest step of the box, from 0 to 65535."""
    is_inside = (degrees >= low) & (degrees <= high)
    if not is_inside.all():
        raise ValueError(
            f"{np.count_nonzero(~is_inside)} points are outside the box, such "
            f"as {degrees[~is_inside][0]}, not from {low} to {high}"
        )
    steps = (degrees - low) / (high - low) * _MAX_STEP
    return np.floor(steps + 0.5).astype(np.int64)


def _deltas(values: np.ndarray, first: np.ndarray) -> np.ndarray:
    """Returns each value minus the one before, and zero at each first."""
    deltas = np.diff(values, prepend=0)
    deltas[first] = 0
    return deltas


def _pack(values: np.ndarray, kind: str) -> bytes:
    """Returns the bytes of a column, whose values must fit in the type."""
    packed = values.astype(kind)
    if not np.array_equal(packed, values):
        raise ValueError(f"a value does not fit in {kind}")
    return packed.tobytes()
