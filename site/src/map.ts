import { AttributionControl, Map as MapLibreMap, setWorkerUrl } from "maplibre-gl";
import workerUrl from "maplibre-gl/dist/maplibre-gl-worker.mjs?url";
import interUrl from "./fonts/inter-latin-wght-normal.woff2?url";
import type { Padding } from "./panel/free-space";
import { buildMapStyle } from "./style/map-style";

// Without this, Vite breaks the path MapLibre 6 derives for its own worker.
setWorkerUrl(workerUrl);

const CITY_VIEW = { center: [-46.65, -23.56], zoom: 12 } satisfies {
  center: [number, number];
  zoom: number;
};

/** Around São Paulo, with room to see the whole city on a wide screen. */
const MAX_BOUNDS: [number, number, number, number] = [-47.35, -24.4, -45.85, -22.95];

/** The layer that the trails go under: the first of the names of the streets. */
export const TRAILS_BEFORE = "highway_name_other";

/** Creates the map, with the city in the middle of what the padding leaves. */
export function createMap(container: string | HTMLElement, padding: Padding): MapLibreMap {
  const map = new MapLibreMap({
    container,
    style: buildMapStyle(interUrl),
    ...CITY_VIEW,
    maxBounds: MAX_BOUNDS,
    renderWorldCopies: false,
    attributionControl: false,
    locale: { "Map.Title": "Mapa" },
  });
  map.setPadding(padding);
  // The credits come with the tiles. `compact: false` keeps them open on small screens.
  map.addControl(new AttributionControl({ compact: false }), "bottom-right");
  return map;
}
