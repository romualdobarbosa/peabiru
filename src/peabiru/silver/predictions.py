"""Types the predictions of an export and matches their stops with the GTFS.

``read_predictions`` does the I/O and ``match_stops`` is pure. Writing
``predictions.parquet`` is left to the command that puts the silver together.

The API names a stop by a code (``cp``) that is the ``stop_id`` of the GTFS. A
prediction is only useful if its stop has a distance along route, so it is
matched with the stops of its own route direction, after the split
(``split.SplitResult.stops``). ``stop_id`` is filled only then: a ``stop_id``
that is not null is always in that table, with the same route and direction.

Otherwise ``stop_id`` is null, ``api_stop_id`` still has the code the API gave,
and ``stop_match`` says why. The split leaves some routes out, so the reference
stops, which have every stop of the GTFS, tell their predictions from those
whose stop does not exist.

A circular route may visit a stop twice. The prediction does not say which
visit it is about, so joining with the stops can give two rows for it.
"""

import pathlib

import pandas as pd
import pyarrow as pa
import pyarrow.compute as pc
import pyarrow.json as pajson

from peabiru.silver import stage

PREDICTIONS_FILE = "predictions.jsonl.gz"

MATCHED = "matched"
"""The stop is one of the route direction."""

STOP_NOT_IN_GTFS = "stop_not_in_gtfs"
"""No route of the GTFS has the stop."""

ROUTE_EXCLUDED = "route_excluded"
"""The route has the stop, but the split left the route out (ADR 0017)."""

STOP_NOT_IN_ROUTE_DIRECTION = "stop_not_in_route_direction"
"""The stop is in the GTFS, but not in this route direction."""

STOP_MATCHES = (
    MATCHED,
    STOP_NOT_IN_GTFS,
    ROUTE_EXCLUDED,
    STOP_NOT_IN_ROUTE_DIRECTION,
)
"""Every value of ``stop_match``."""

SCHEMA = pa.schema(
    [
        ("prediction_id", pa.string()),
        ("vehicle_id", pa.string()),
        ("route_id", pa.string()),
        ("direction_id", pa.int64()),
        ("api_stop_id", pa.string()),
        ("queried_at", stage._TIMESTAMP),
        ("arrival_at", stage._TIMESTAMP),
    ]
)
"""Columns of the predictions, before the match."""

_SORT_KEYS = [
    ("vehicle_id", "ascending"),
    ("queried_at", "ascending"),
    ("prediction_id", "ascending"),
]

# The fields used from a bronze prediction, in canonical Extended JSON.
_INT = pa.struct([("$numberInt", pa.string())])
_DOCUMENT_SCHEMA = pa.schema(
    [
        ("_id", pa.string()),
        ("vehicle_id", pa.string()),
        ("route", pa.string()),
        ("direction", _INT),
        ("stop_id", _INT),
        ("queried_at", stage._DATE),
        ("arrival_at", stage._DATE),
    ]
)


def read_predictions(export_dir: pathlib.Path) -> pd.DataFrame:
    """Reads the predictions of an export.

    Args:
        export_dir: An export directory, the one with ``manifest.json``.

    Returns:
        The columns of ``SCHEMA``, sorted by vehicle and query moment. A run
        without predictions gives no rows, with the same columns and types.

    Raises:
        stage.StageError: If the export has no predictions file, a prediction
            lacks a field or has an unknown direction, or the count differs
            from the one in the export manifest.
    """
    path = export_dir / PREDICTIONS_FILE
    entry = stage._export_files(export_dir).get(PREDICTIONS_FILE)
    if entry is None:
        raise stage.StageError(
            f"the manifest of {export_dir} has no {PREDICTIONS_FILE}; "
            "export the collection run again"
        )
    expected = entry["count"]
    # An empty file is not valid JSON for pyarrow.
    table = _read_table(path) if expected else SCHEMA.empty_table()
    if table.num_rows != expected:
        raise stage.StageError(
            f"{path} has {table.num_rows} predictions, but the export "
            f"manifest says {expected}"
        )
    return table.sort_by(_SORT_KEYS).to_pandas()


def match_stops(
    predictions: pd.DataFrame,
    stops: pd.DataFrame,
    reference_stops: pd.DataFrame,
) -> pd.DataFrame:
    """Matches the stop of each prediction with the GTFS.

    Args:
        predictions: From ``read_predictions``.
        stops: The stops after the split, ``split.SplitResult.stops``.
        reference_stops: The stops before it, the reference
            ``stops.parquet``.

    Returns:
        The same rows in the same order, with two more columns: ``stop_id``,
        null if the stop did not match, and ``stop_match``, one of
        ``STOP_MATCHES``.
    """
    code = predictions["api_stop_id"]
    route = predictions["route_id"]
    matched = _is_in(
        [route, predictions["direction_id"], code],
        stops[["route_id", "direction_id", "stop_id"]],
    )
    on_route = _is_in([route, code], reference_stops[["route_id", "stop_id"]])

    # Each line overrides the ones before it.
    stop_match = pd.Series(
        STOP_NOT_IN_ROUTE_DIRECTION, index=predictions.index, dtype="str"
    )
    stop_match[on_route & ~route.isin(stops["route_id"])] = ROUTE_EXCLUDED
    stop_match[~code.isin(reference_stops["stop_id"])] = STOP_NOT_IN_GTFS
    stop_match[matched] = MATCHED
    return predictions.assign(
        stop_id=code.where(matched), stop_match=stop_match
    )


def count_matches(predictions: pd.DataFrame) -> dict[str, int]:
    """Counts the predictions by ``stop_match``, including the zeros.

    Args:
        predictions: From ``match_stops``.

    Returns:
        The count of each of ``STOP_MATCHES``.
    """
    counts = predictions["stop_match"].value_counts()
    return {name: int(counts.get(name, 0)) for name in STOP_MATCHES}


def _is_in(columns: list[pd.Series], keys: pd.DataFrame) -> pd.Series:
    """Whether each row of ``columns`` is one of the rows of ``keys``."""
    rows = pd.MultiIndex.from_arrays(columns)
    found = rows.isin(pd.MultiIndex.from_frame(keys.drop_duplicates()))
    return pd.Series(found, index=columns[0].index, dtype="bool")


def _read_table(path: pathlib.Path) -> pa.Table:
    """Reads a gzip JSONL file, keeping only the columns of ``SCHEMA``."""
    with (
        pa.input_stream(path, compression="gzip") as stream,
        pajson.open_json(
            stream,
            read_options=pajson.ReadOptions(block_size=stage._JSON_BLOCK_BYTES),
            parse_options=pajson.ParseOptions(
                explicit_schema=_DOCUMENT_SCHEMA,
                unexpected_field_behavior="ignore",
            ),
        ) as reader,
    ):
        return pa.concat_tables(
            _to_predictions(pa.Table.from_batches([batch])) for batch in reader
        )


def _to_predictions(documents: pa.Table) -> pa.Table:
    """Turns bronze documents into typed predictions."""
    direction = pc.struct_field(documents["direction"], "$numberInt")
    columns = {
        "prediction_id": documents["_id"],
        "vehicle_id": documents["vehicle_id"],
        "route_id": documents["route"],
        "direction_id": pc.subtract(direction.cast(pa.int64()), 1),
        "api_stop_id": pc.struct_field(documents["stop_id"], "$numberInt"),
        "queried_at": stage._to_timestamp(documents["queried_at"]),
        "arrival_at": stage._to_timestamp(documents["arrival_at"]),
    }
    for name, column in columns.items():
        if column.null_count:
            raise stage.StageError(
                f"{column.null_count} predictions have no {name}"
            )
    unknown = set(pc.unique(columns["direction_id"]).to_pylist()) - {0, 1}
    if unknown:
        raise stage.StageError(
            f"unknown API direction {min(unknown) + 1}; expected 1 or 2"
        )
    return pa.table(columns, schema=SCHEMA)
