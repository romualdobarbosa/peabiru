"""The manifest of the reference layers: where each file came from.

``manifest.json`` sits next to the files it describes and has one entry per
file under ``"files"``, keyed by file name. Each command updates only the
entries of the files it writes, so the GTFS and GeoSampa commands share it.
The JSON is written with sorted keys, so the same entries give the same bytes.
"""

from collections.abc import Iterable
import dataclasses
import json
import pathlib

FILE_NAME = "manifest.json"


@dataclasses.dataclass(frozen=True)
class Entry:
    """Origin of one output file.

    Attributes:
        file: output file name, relative to the manifest directory.
        source: who publishes the data, e.g. ``"SPTrans GTFS"``.
        url: where the data is published.
        date: ISO date of the download (``YYYY-MM-DD``).
        license: license or terms of use of the source.
        crs: CRS of the geometries, or None for a table without geometry.
        feature_count: number of rows in the file.
        input_file: name of the downloaded file the output was built from,
            when there is one.
    """

    file: str
    source: str
    url: str
    date: str
    license: str
    crs: str | None
    feature_count: int
    input_file: str | None = None


def read(path: pathlib.Path) -> dict[str, dict]:
    """Returns the entries of a manifest by file name, empty if missing."""
    if not path.exists():
        return {}
    return json.loads(path.read_text(encoding="utf-8"))["files"]


def update(path: pathlib.Path, entries: Iterable[Entry]) -> None:
    """Adds or replaces entries in the manifest, keeping the others."""
    files = read(path)
    for entry in entries:
        files[entry.file] = dataclasses.asdict(entry)
    path.parent.mkdir(parents=True, exist_ok=True)
    text = json.dumps(
        {"files": files}, ensure_ascii=False, indent=2, sort_keys=True
    )
    path.write_text(text + "\n", encoding="utf-8")
