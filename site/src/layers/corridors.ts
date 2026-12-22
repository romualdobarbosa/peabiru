import type { Map as MapLibreMap } from "maplibre-gl";

/** Blue, so that it is neither a bus nor the gray of the subway. */
export const CORRIDOR_COLOR = "#4C7BD9";

/**
 * Draws the bus corridors of `reference.json` as thin lines.
 *
 * @param url Where the file is, from the page.
 * @param beforeId The layer that they go under.
 */
export function addCorridors(map: MapLibreMap, url: string, beforeId: string): void {
  map.addSource("corridors", { type: "geojson", data: url });
  map.addLayer(
    {
      id: "corridors",
      type: "line",
      source: "corridors",
      layout: { "line-cap": "round", "line-join": "round" },
      paint: {
        "line-color": CORRIDOR_COLOR,
        "line-opacity": 0.7,
        "line-width": ["interpolate", ["linear"], ["zoom"], 10, 0.8, 14, 1.6, 17, 2.4],
      },
    },
    beforeId,
  );
}
