import { AttributionControl, Map as MapLibreMap, setWorkerUrl } from "maplibre-gl";
import workerUrl from "maplibre-gl/dist/maplibre-gl-worker.mjs?url";
import interUrl from "./fonts/inter-latin-wght-normal.woff2?url";
import { buildMapStyle } from "./style/map-style";

// Without this, Vite breaks the path MapLibre 6 derives for its own worker.
setWorkerUrl(workerUrl);

const CITY_VIEW = { center: [-46.65, -23.56], zoom: 12 } satisfies {
  center: [number, number];
  zoom: number;
};

export function createMap(container: string | HTMLElement): MapLibreMap {
  const map = new MapLibreMap({
    container,
    style: buildMapStyle(interUrl),
    ...CITY_VIEW,
    renderWorldCopies: false,
    attributionControl: false,
    locale: { "Map.Title": "Mapa" },
  });
  // The credits come with the tiles. `compact: false` keeps them open on small screens.
  map.addControl(new AttributionControl({ compact: false }), "bottom-right");
  return map;
}
