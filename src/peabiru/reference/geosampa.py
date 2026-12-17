"""Corridors, subprefectures, districts and the city boundary from GeoSampa.

Downloads three layers of the São Paulo city GeoSampa WFS (ADR 0010) and
writes one GeoParquet per layer, in EPSG:31983, the projection GeoSampa
publishes natively, so nothing is reprojected:

- ``corridors.parquet``: layer ``corredor_onibus``.
- ``subprefectures.parquet``: layer ``subprefeitura``.
- ``districts.parquet``: layer ``distrito_municipal``.
- ``city_boundary.parquet``: the subprefectures dissolved into one row.

The layers keep the WFS attributes as published, plus ``feature_id``, the
WFS feature id (e.g. ``subprefeitura.12``). Rows are sorted by the number in
``feature_id``, so the same answer from the WFS gives the same bytes.

GetFeature is paged with ``startIndex`` and ``count`` (WFS 2.0). The service
answers in GeoJSON with a ``crs`` member, which must name EPSG:31983.
"""

import dataclasses
import datetime as dt
import pathlib
from typing import Any

import geopandas as gpd
import httpx
import pyproj
import shapely

from peabiru.reference import manifest

WFS_URL = "https://wfs.geosampa.prefeitura.sp.gov.br/geoserver/geoportal/wfs"
WORKSPACE = "geoportal"
CRS = "EPSG:31983"

SOURCE = "GeoSampa (Prefeitura de São Paulo)"
LICENSE = "CC BY-SA 4.0"

# The service's default and maximum count (CountDefault) is 30000.
PAGE_SIZE = 10000
REQUEST_TIMEOUT_S = 120.0

CORRIDORS_FILE = "corridors.parquet"
SUBPREFECTURES_FILE = "subprefectures.parquet"
DISTRICTS_FILE = "districts.parquet"
CITY_BOUNDARY_FILE = "city_boundary.parquet"

# Output file of each WFS layer.
LAYERS = {
    "corredor_onibus": CORRIDORS_FILE,
    "subprefeitura": SUBPREFECTURES_FILE,
    "distrito_municipal": DISTRICTS_FILE,
}
CITY_NAME = "São Paulo"

# The subprefectures do not share edges exactly, so their union has thin
# holes along the borders (234 on 2026-12-17, none wider than 0.51 m).
# Holes narrower than this are filled; a wider one is kept, so the check
# of the boundary catches it.
BOUNDARY_GAP_MAX_WIDTH_M = 2.0

# Transport used when ``build`` gets none; tests replace it with a mock.
DEFAULT_TRANSPORT: httpx.BaseTransport | None = None


@dataclasses.dataclass(frozen=True)
class BuildResult:
    """What ``build`` wrote: number of features per output file."""

    corridors: int
    subprefectures: int
    districts: int


def _params(layer: str) -> dict[str, str]:
    return {
        "service": "WFS",
        "version": "2.0.0",
        "request": "GetFeature",
        "typeNames": f"{WORKSPACE}:{layer}",
        "outputFormat": "application/json",
        "srsName": CRS,
    }


def layer_url(layer: str) -> str:
    """Returns the GetFeature URL of a layer, without paging, for the record."""
    query = "&".join(f"{key}={value}" for key, value in _params(layer).items())
    return f"{WFS_URL}?{query}"


def _feature_order(feature: dict[str, Any]) -> tuple[str, int, str]:
    """Sorts ``layer.2`` before ``layer.10``, then by the whole id."""
    feature_id = str(feature.get("id", ""))
    prefix, _, number = feature_id.rpartition(".")
    if number.isdigit():
        return prefix, int(number), feature_id
    return feature_id, -1, feature_id


def _check_crs(layer: str, answer: dict[str, Any]) -> None:
    name = (answer.get("crs") or {}).get("properties", {}).get("name")
    if name is None:
        raise ValueError(f"WFS answer for {layer} has no crs")
    if pyproj.CRS.from_user_input(name) != pyproj.CRS.from_user_input(CRS):
        raise ValueError(f"WFS answer for {layer} is in {name}, not {CRS}")


def fetch_layer(
    client: httpx.Client, layer: str, page_size: int = PAGE_SIZE
) -> gpd.GeoDataFrame:
    """Downloads every feature of a WFS layer, page by page.

    Args:
        client: HTTP client to call the WFS with.
        layer: layer name without the workspace, e.g. ``"subprefeitura"``.
        page_size: features asked for in each request.

    Returns:
        The features in EPSG:31983 with ``feature_id``, the WFS attributes
        and the geometry, sorted by ``feature_id``.

    Raises:
        httpx.HTTPStatusError: the WFS answered with an error status.
        ValueError: the answer is not in EPSG:31983 or has no features.
    """
    features: list[dict[str, Any]] = []
    start = 0
    while True:
        response = client.get(
            WFS_URL,
            params={
                **_params(layer),
                "count": str(page_size),
                "startIndex": str(start),
            },
        )
        response.raise_for_status()
        answer = response.json()
        _check_crs(layer, answer)
        page = answer.get("features", [])
        features.extend(page)
        start += len(page)
        if len(page) < page_size:
            break
    if not features:
        raise ValueError(f"WFS layer {layer} has no features")

    features.sort(key=_feature_order)
    for feature in features:
        feature["properties"] = {
            "feature_id": feature.get("id"),
            **(feature.get("properties") or {}),
        }
    return gpd.GeoDataFrame.from_features(features, crs=CRS)


def _is_gap(ring: shapely.LinearRing) -> bool:
    """A hole is a gap when it vanishes under a half-width inward buffer."""
    return shapely.Polygon(ring).buffer(-BOUNDARY_GAP_MAX_WIDTH_M / 2).is_empty


def _fill_gaps(polygon: shapely.Polygon) -> shapely.Polygon:
    holes = [ring for ring in polygon.interiors if not _is_gap(ring)]
    return shapely.Polygon(polygon.exterior, holes)


def city_boundary(subprefectures: gpd.GeoDataFrame) -> gpd.GeoDataFrame:
    """Dissolves the subprefectures into one polygon of the whole city.

    Holes narrower than ``BOUNDARY_GAP_MAX_WIDTH_M``, the gaps between
    neighbouring subprefectures, are filled.
    """
    union = shapely.union_all(subprefectures.geometry.to_numpy())
    parts = [_fill_gaps(part) for part in getattr(union, "geoms", [union])]
    geometry = shapely.normalize(
        parts[0] if len(parts) == 1 else shapely.MultiPolygon(parts)
    )
    return gpd.GeoDataFrame(
        {"name": [CITY_NAME]}, geometry=[geometry], crs=subprefectures.crs
    )


def build(
    out_dir: pathlib.Path,
    download_date: dt.date,
    transport: httpx.BaseTransport | None = None,
) -> BuildResult:
    """Downloads the layers, writes the GeoParquets and the manifest entries.

    Args:
        out_dir: directory for the Parquet files and ``manifest.json``.
        download_date: date of the download, recorded in the manifest.
        transport: httpx transport; tests pass an ``httpx.MockTransport``.
            Defaults to ``DEFAULT_TRANSPORT``.

    Returns:
        The number of features written per layer.
    """
    transport = transport or DEFAULT_TRANSPORT
    with httpx.Client(transport=transport, timeout=REQUEST_TIMEOUT_S) as client:
        layers = {layer: fetch_layer(client, layer) for layer in LAYERS}
    boundary = city_boundary(layers["subprefeitura"])

    out_dir.mkdir(parents=True, exist_ok=True)
    common = {
        "source": SOURCE,
        "date": download_date.isoformat(),
        "license": LICENSE,
        "crs": CRS,
    }
    entries = []
    for layer, file in LAYERS.items():
        layers[layer].to_parquet(out_dir / file, index=False)
        entries.append(
            manifest.Entry(
                file=file,
                url=layer_url(layer),
                feature_count=len(layers[layer]),
                **common,
            )
        )
    boundary.to_parquet(out_dir / CITY_BOUNDARY_FILE, index=False)
    entries.append(
        manifest.Entry(
            file=CITY_BOUNDARY_FILE,
            url=layer_url("subprefeitura"),
            feature_count=len(boundary),
            **common,
        )
    )
    manifest.update(out_dir / manifest.FILE_NAME, entries)
    return BuildResult(
        corridors=len(layers["corredor_onibus"]),
        subprefectures=len(layers["subprefeitura"]),
        districts=len(layers["distrito_municipal"]),
    )
