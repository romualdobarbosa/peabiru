"""The replay of dbt against an independent account, over the sample.

The account is written here, from docs/spec/SPEC-gold.md, with pandas over the
local silver: a reading goes when the one before it and the one after it, in
the same trip, are at exactly the same position.
"""

import numpy as np
import pandas as pd
import pytest

from peabiru.silver import build

pytestmark = pytest.mark.bigquery


@pytest.fixture(scope="module")
def readings(sample_dir, sample_run) -> pd.DataFrame:
    """The readings with a trip of the routes loaded, in trip and time order."""
    routes = list(sample_run.route_directions["route_id"].unique())
    rows = pd.read_parquet(
        sample_dir / build.READINGS_FILE,
        columns=[
            "trip_id",
            "route_id",
            "captured_at",
            "lon",
            "lat",
            "distance_along_m",
        ],
        filters=[("route_id", "in", routes)],
    )
    rows = rows[rows["trip_id"].notna()]
    return rows.sort_values(["trip_id", "captured_at"], ignore_index=True)


@pytest.fixture(scope="module")
def kept(readings) -> pd.DataFrame:
    """The readings that the replay keeps."""
    trip = readings.groupby("trip_id")
    same_as = {
        step: (readings["lon"] == trip["lon"].shift(step))
        & (readings["lat"] == trip["lat"].shift(step))
        for step in (1, -1)
    }
    return readings[~(same_as[1] & same_as[-1])]


@pytest.fixture(scope="module")
def trip_keys(sample_dir) -> pd.Series:
    """The ``trip_key`` of each ``trip_id``, by the rule of ``gold.load``."""
    trip_ids = pd.read_parquet(
        sample_dir / build.TRIPS_FILE, columns=["trip_id"]
    )["trip_id"]
    ordered = sorted(trip_ids)
    return pd.Series(range(1, len(ordered) + 1), index=ordered)


@pytest.fixture(scope="module")
def replay(client, dataset, trip_keys) -> dict[str, dict[str, np.ndarray]]:
    """Each trajectory of dbt, by ``trip_id``."""
    query = f"""
        SELECT trip_key, instants, lons, lats, distances_m
        FROM {dataset}.replay_trips
    """
    trip_ids = pd.Series(trip_keys.index, index=trip_keys.to_numpy())
    return {
        trip_ids[row.trip_key]: {
            "instants": _naive_us(pd.Series(list(row.instants))),
            "lons": np.array(row.lons),
            "lats": np.array(row.lats),
            "distances_m": np.array(row.distances_m),
        }
        for row in client.query_and_wait(query)
    }


def _naive_us(instants: pd.Series) -> np.ndarray:
    """The instants in UTC, as microseconds without time zone."""
    utc = pd.to_datetime(instants, utc=True).dt.tz_localize(None)
    return utc.to_numpy("datetime64[us]")


def test_one_trajectory_per_trip(replay, readings):
    assert set(replay) == set(readings["trip_id"])


def test_same_readings_kept(replay, kept):
    for trip_id, rows in kept.groupby("trip_id"):
        trajectory = replay[trip_id]
        np.testing.assert_array_equal(
            trajectory["instants"],
            _naive_us(rows["captured_at"]),
            err_msg=trip_id,
        )
        np.testing.assert_array_equal(trajectory["lons"], rows["lon"])
        np.testing.assert_array_equal(trajectory["lats"], rows["lat"])
        np.testing.assert_array_equal(
            trajectory["distances_m"], rows["distance_along_m"]
        )


def test_some_readings_left_out(readings, kept):
    # A sample with no stand would prove nothing about the rule.
    assert 0 < len(kept) < len(readings)


def test_every_reading_comes_back_from_the_trajectory(replay, readings):
    """Drawing a line between the kept positions gives every original one."""
    for trip_id, rows in readings.groupby("trip_id"):
        trajectory = replay[trip_id]
        kept_at = trajectory["instants"].astype(np.int64)
        read_at = _naive_us(rows["captured_at"]).astype(np.int64)
        for axis, column in (("lons", "lon"), ("lats", "lat")):
            np.testing.assert_array_equal(
                np.interp(read_at, kept_at, trajectory[axis]),
                rows[column].to_numpy(),
                err_msg=trip_id,
            )
