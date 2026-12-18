"""Live positions in Redis: where each bus is now (ADR 0005).

Every new snapshot updates, for each vehicle in it, four keys under a
prefix (``peabiru:live`` by default):

- ``<prefix>:positions``: geo set with the latest position (GEOADD), read
  by ``peabiru near`` through GEOSEARCH.
- ``<prefix>:vehicles``: hash, vehicle id to a JSON state (route, latest
  ``captured_at``, last move and where it happened).
- ``<prefix>:seen``: sorted set, vehicle id to the epoch of its latest
  ``captured_at``.
- ``<prefix>:moved``: sorted set, vehicle id to the epoch of its last
  position change.

Definitions, all on the ``captured_at`` of the readings (the SPTrans clock),
never on the local clock:

- Last move (``moved_at``): ``captured_at`` of the first reading at the
  current spot. A reading less than ``MOVED_AFTER_M`` from that spot is the
  same spot, so GPS jitter of a parked bus is not a move, while a slow drift
  counts once it adds up. A vehicle seen for the first time has moved at
  its first reading, since nothing earlier is known.
- Active: seen (latest ``captured_at``) at most ``ACTIVE_WITHIN_S`` before
  ``now``. Vehicles older than that have left the API (end of service, GPS
  off) and are dropped from all keys on the next update.
- Stopped: active, and last move more than ``stopped_after_s`` before
  ``now``.

``now`` is the reception time of the snapshot when updating and the time
of the query when counting. Readings older than the stored one for the same
vehicle (a retried snapshot, for instance) are ignored.

Redis holds only the present; it is not a source for silver.
"""

from collections.abc import Iterable
import dataclasses
import datetime as dt
import json
import math

import redis

from peabiru.collector import models

DEFAULT_PREFIX = "peabiru:live"
"""Prefix of the keys the collector writes."""

ACTIVE_WITHIN_S = 300
"""A vehicle is active if seen at most this long ago: 30 polls at 10 s.

The API lists the buses in service, and a parked bus in service keeps
sending readings with new ``captured_at``. Missing for 5 minutes means it
left service or lost its GPS; counting it would inflate ``vehicles_active``
and make every bus that ends its trip look stopped.
"""

MOVED_AFTER_M = 10.0
"""Distance from the last spot that counts as a position change.

Below it is GPS noise of a vehicle that did not move. A bus doing 10 m in
10 s (3.6 km/h) is, for this purpose, stopped.
"""

REDIS_TIMEOUT_S = 5
"""How long a Redis call waits before failing."""

_EARTH_RADIUS_M = 6_371_008.8


@dataclasses.dataclass(frozen=True)
class UpdateResult:
    """What one update did.

    Attributes:
        updated: Vehicles whose position was written.
        moved: Of those, how many changed position (new vehicles included).
        dropped: Vehicles removed for not being seen within
            ``ACTIVE_WITHIN_S``.
    """

    updated: int
    moved: int
    dropped: int


@dataclasses.dataclass(frozen=True)
class VehicleCounts:
    """Active and stopped vehicles at a moment. See the module docstring.

    Attributes:
        active: Vehicles seen within ``ACTIVE_WITHIN_S``.
        stopped: Active vehicles without a move for more than
            ``stopped_after_s``.
    """

    active: int
    stopped: int


@dataclasses.dataclass(frozen=True)
class NearbyVehicle:
    """A vehicle found by ``near``.

    Attributes:
        vehicle_id: Vehicle prefix.
        route: Full route sign, ``lt-tl``.
        distance_m: Distance from the searched point, in meters.
    """

    vehicle_id: str
    route: str
    distance_m: float


@dataclasses.dataclass(frozen=True)
class VehicleState:
    """What Redis knows about one vehicle.

    Attributes:
        route: Full route sign of the latest reading.
        seen_at: ``captured_at`` of the latest reading. Aware, UTC.
        moved_at: ``captured_at`` of the last position change. Aware, UTC.
        anchor_lat: Latitude of the spot of the last change.
        anchor_lon: Longitude of the spot of the last change.
    """

    route: str
    seen_at: dt.datetime
    moved_at: dt.datetime
    anchor_lat: float
    anchor_lon: float

    def to_json(self) -> str:
        """Serializes the state for the hash."""
        return json.dumps(
            {
                "route": self.route,
                "seen_at": self.seen_at.isoformat(),
                "moved_at": self.moved_at.isoformat(),
                "anchor": [self.anchor_lon, self.anchor_lat],
            }
        )

    @classmethod
    def from_json(cls, text: str) -> "VehicleState":
        """Reads a state written by ``to_json``."""
        data = json.loads(text)
        lon, lat = data["anchor"]
        return cls(
            route=data["route"],
            seen_at=dt.datetime.fromisoformat(data["seen_at"]),
            moved_at=dt.datetime.fromisoformat(data["moved_at"]),
            anchor_lat=lat,
            anchor_lon=lon,
        )


def distance_m(lat1: float, lon1: float, lat2: float, lon2: float) -> float:
    """Great-circle distance between two points (haversine), in meters.

    Args:
        lat1: Latitude of the first point.
        lon1: Longitude of the first point.
        lat2: Latitude of the second point.
        lon2: Longitude of the second point.

    Returns:
        The distance in meters.
    """
    phi1, phi2 = math.radians(lat1), math.radians(lat2)
    d_phi = phi2 - phi1
    d_lambda = math.radians(lon2 - lon1)
    a = (
        math.sin(d_phi / 2) ** 2
        + math.cos(phi1) * math.cos(phi2) * math.sin(d_lambda / 2) ** 2
    )
    return 2 * _EARTH_RADIUS_M * math.asin(math.sqrt(a))


def latest_per_vehicle(
    readings: Iterable[models.Reading],
) -> dict[str, models.Reading]:
    """Keeps the reading with the latest ``captured_at`` of each vehicle.

    Args:
        readings: Readings in any order.

    Returns:
        Vehicle id to its latest reading.
    """
    latest: dict[str, models.Reading] = {}
    for reading in readings:
        current = latest.get(reading.vehicle_id)
        if current is None or reading.captured_at > current.captured_at:
            latest[reading.vehicle_id] = reading
    return latest


def connect(url: str) -> redis.Redis:
    """Builds a Redis client that answers strings and fails fast.

    Args:
        url: Redis URL, e.g. ``redis://localhost:6379/0``.

    Returns:
        The client. Nothing is sent until the first command.
    """
    return redis.Redis.from_url(
        url,
        decode_responses=True,
        socket_timeout=REDIS_TIMEOUT_S,
        socket_connect_timeout=REDIS_TIMEOUT_S,
    )


class LivePositions:
    """The latest position of each vehicle, kept in Redis."""

    def __init__(
        self,
        client: redis.Redis,
        *,
        stopped_after_s: int,
        prefix: str = DEFAULT_PREFIX,
    ) -> None:
        """Wraps a client. Nothing is sent until a method is called.

        Args:
            client: Redis client built with ``decode_responses=True``.
            stopped_after_s: Seconds without a move after which an active
                vehicle counts as stopped (``STOPPED_AFTER_S``).
            prefix: Prefix of every key. Tests use a unique one.
        """
        self._redis = client
        self._stopped_after_s = stopped_after_s
        self._positions = f"{prefix}:positions"
        self._vehicles = f"{prefix}:vehicles"
        self._seen = f"{prefix}:seen"
        self._moved = f"{prefix}:moved"

    def update(
        self, readings: Iterable[models.Reading], *, now: dt.datetime
    ) -> UpdateResult:
        """Writes the latest position of each vehicle and drops stale ones.

        Args:
            readings: Readings of one snapshot (or more).
            now: Reception time of the snapshot. Aware.

        Returns:
            What was written and dropped.

        Raises:
            redis.RedisError: If Redis fails.
        """
        latest = latest_per_vehicle(readings)
        ids = list(latest)
        stored = self._redis.hmget(self._vehicles, ids) if ids else []
        states: dict[str, VehicleState] = {}
        moved = 0
        for vehicle_id, text in zip(ids, stored, strict=True):
            reading = latest[vehicle_id]
            previous = None if text is None else VehicleState.from_json(text)
            if previous is not None and reading.captured_at <= previous.seen_at:
                continue
            state = _next_state(previous, reading)
            moved += previous is None or state.moved_at != previous.moved_at
            states[vehicle_id] = state

        pipe = self._redis.pipeline(transaction=False)
        if states:
            geo: list[float | str] = []
            for vehicle_id in states:
                lon, lat = latest[vehicle_id].location.coordinates
                geo.extend((lon, lat, vehicle_id))
            pipe.geoadd(self._positions, geo)
            pipe.hset(
                self._vehicles,
                mapping={k: s.to_json() for k, s in states.items()},
            )
            pipe.zadd(
                self._seen,
                {k: s.seen_at.timestamp() for k, s in states.items()},
            )
            pipe.zadd(
                self._moved,
                {k: s.moved_at.timestamp() for k, s in states.items()},
            )
        pipe.execute()
        dropped = self._drop_stale(now)
        return UpdateResult(updated=len(states), moved=moved, dropped=dropped)

    def counts(self, *, now: dt.datetime) -> VehicleCounts:
        """Counts active and stopped vehicles. Only reads.

        Args:
            now: The moment to count at. Aware.

        Returns:
            The counts. See the module docstring for the definitions.

        Raises:
            redis.RedisError: If Redis fails.
        """
        active_since = now.timestamp() - ACTIVE_WITHIN_S
        active = self._redis.zcount(self._seen, active_since, "+inf")
        still_since = now.timestamp() - self._stopped_after_s
        candidates = self._redis.zrangebyscore(
            self._moved, "-inf", f"({still_since}"
        )
        stopped = 0
        if candidates:
            seen = self._redis.zmscore(self._seen, candidates)
            stopped = sum(s is not None and s >= active_since for s in seen)
        return VehicleCounts(active=active, stopped=stopped)

    def near(
        self, lat: float, lon: float, radius_m: float
    ) -> list[NearbyVehicle]:
        """Vehicles within a radius of a point, nearest first (GEOSEARCH).

        Args:
            lat: Latitude of the point.
            lon: Longitude of the point.
            radius_m: Radius in meters.

        Returns:
            The vehicles found, with route and distance.

        Raises:
            redis.RedisError: If Redis fails.
        """
        found = self._redis.geosearch(
            self._positions,
            longitude=lon,
            latitude=lat,
            radius=radius_m,
            unit="m",
            withdist=True,
            sort="ASC",
        )
        if not found:
            return []
        ids = [vehicle_id for vehicle_id, _ in found]
        texts = self._redis.hmget(self._vehicles, ids)
        return [
            NearbyVehicle(
                vehicle_id=vehicle_id,
                route="?"
                if text is None
                else VehicleState.from_json(text).route,
                distance_m=float(distance),
            )
            for (vehicle_id, distance), text in zip(found, texts, strict=True)
        ]

    def vehicle(self, vehicle_id: str) -> VehicleState | None:
        """The stored state of one vehicle, or None if Redis has none.

        Args:
            vehicle_id: Vehicle prefix.

        Returns:
            Its state, or None.
        """
        text = self._redis.hget(self._vehicles, vehicle_id)
        return None if text is None else VehicleState.from_json(text)

    def _drop_stale(self, now: dt.datetime) -> int:
        cutoff = now.timestamp() - ACTIVE_WITHIN_S
        stale = self._redis.zrangebyscore(self._seen, "-inf", f"({cutoff}")
        if not stale:
            return 0
        pipe = self._redis.pipeline(transaction=False)
        pipe.zrem(self._positions, *stale)
        pipe.hdel(self._vehicles, *stale)
        pipe.zrem(self._seen, *stale)
        pipe.zrem(self._moved, *stale)
        pipe.execute()
        return len(stale)


def _next_state(
    previous: VehicleState | None, reading: models.Reading
) -> VehicleState:
    lon, lat = reading.location.coordinates
    at = reading.captured_at.astimezone(dt.UTC)
    if previous is None or (
        distance_m(previous.anchor_lat, previous.anchor_lon, lat, lon)
        > MOVED_AFTER_M
    ):
        return VehicleState(reading.route, at, at, lat, lon)
    return dataclasses.replace(previous, route=reading.route, seen_at=at)


def find_near(
    redis_url: str, lat: float, lon: float, radius_m: float
) -> list[NearbyVehicle]:
    """Connects to Redis and runs ``LivePositions.near``. Used by the CLI.

    Args:
        redis_url: Redis URL (``REDIS_URL``).
        lat: Latitude of the point.
        lon: Longitude of the point.
        radius_m: Radius in meters.

    Returns:
        The vehicles found, nearest first.

    Raises:
        redis.RedisError: If Redis fails.
    """
    client = connect(redis_url)
    try:
        # stopped_after_s does not matter for a geo search.
        positions = LivePositions(
            client, stopped_after_s=1, prefix=DEFAULT_PREFIX
        )
        return positions.near(lat, lon, radius_m)
    finally:
        client.close()
