import type {
  ExpressionSpecification,
  LayerSpecification,
  LineLayerSpecification,
  StyleSpecification,
} from "maplibre-gl";
import darkStyle from "./openfreemap-dark.json";

const BACKGROUND = "#0B1220";
const WATER = "#13243B";
const GREEN = "#0F1C26";
const BUILDING = "#0E1830";
const MAJOR_ROAD = "#1A2740";

/** Paint changes over the OpenFreeMap `dark` style, by layer id. */
const PAINT: Record<string, Record<string, string>> = {
  background: { "background-color": BACKGROUND },
  water: { "fill-color": WATER },
  waterway: { "line-color": WATER },
  landcover_wood: { "fill-color": GREEN },
  landuse_park: { "fill-color": GREEN },
  landuse_residential: { "fill-color": "#0D1628" },
  building: { "fill-color": BUILDING, "fill-outline-color": "#15213A" },
  "aeroway-area": { "fill-color": BUILDING },
  "aeroway-runway": { "line-color": MAJOR_ROAD },
  highway_path: { "line-color": "#111B2E" },
  highway_minor: { "line-color": "#141F35" },
  highway_major_casing: { "line-color": "#1F2D47" },
  highway_major_inner: { "line-color": MAJOR_ROAD },
  highway_major_subtle: { "line-color": MAJOR_ROAD },
  highway_motorway_casing: { "line-color": "#2A3B5A" },
  highway_motorway_inner: { "line-color": "#24344F" },
  highway_motorway_subtle: { "line-color": MAJOR_ROAD },
  highway_name_other: { "text-color": "#5C6F8E", "text-halo-color": BACKGROUND },
  highway_name_motorway: { "text-color": "#6F84A3" },
  water_name: { "text-color": "#4D6A93", "text-halo-color": BACKGROUND },
};

const PLACE_PAINT = {
  "text-color": "#7F93B2",
  "text-halo-color": "rgba(11,18,32,0.85)",
  "text-halo-width": 1.2,
};

const REMOVED_LAYERS =
  /^(railway|boundary_|road_oneway)|^aeroway-(taxiway|runway-casing)$/;

const STREET_NAME_MIN_ZOOM = 14;

/**
 * Font name of the OpenFreeMap glyph server. Inter is declared under it in `font-faces`,
 * so characters Inter lacks fall back to the Noto Sans of the server.
 */
const LABEL_FONT = "Noto Sans Regular";

/**
 * Portuguese name, or the local name when there is none. Some `name:pt` values carry a
 * Wikipedia-style suffix, as in "Pinheiros (bairro)"; the local name is used for those too.
 */
export const PORTUGUESE_NAME: ExpressionSpecification = [
  "case",
  ["all", ["has", "name:pt"], ["!", ["in", "(", ["get", "name:pt"]]]],
  ["get", "name:pt"],
  ["get", "name"],
];

/** Subway and commuter rail, tunnels included, from the same tiles. Orientation only. */
const RAIL_LAYER: LineLayerSpecification = {
  id: "rail",
  type: "line",
  source: "openmaptiles",
  "source-layer": "transportation",
  filter: ["match", ["get", "class"], ["rail", "transit"], true, false],
  paint: {
    "line-color": "#8FA3BF",
    "line-opacity": 0.4,
    "line-width": ["interpolate", ["linear"], ["zoom"], 10, 0.6, 14, 1.4, 17, 2],
  },
};

function restyleLayer(original: LayerSpecification): LayerSpecification {
  const layer = structuredClone(original);
  const paint: Record<string, unknown> = { ...layer.paint, ...PAINT[layer.id] };
  // The sprite does not have the pattern this style asks for, which would hide the color.
  delete paint["fill-pattern"];

  if (layer.type === "symbol") {
    if (layer.id.startsWith("place_")) Object.assign(paint, PLACE_PAINT);
    if (layer.id === "highway_name_other") layer.minzoom = STREET_NAME_MIN_ZOOM;
    const usesName = JSON.stringify(layer.layout?.["text-field"] ?? "").includes('"name_en"');
    layer.layout = {
      ...layer.layout,
      "text-font": [LABEL_FONT],
      ...(usesName && { "text-field": PORTUGUESE_NAME }),
    };
    // The dot of the cities, for zooms below 9, is not in the sprite either.
    if (layer.id.startsWith("place_")) delete layer.layout["icon-image"];
  }

  return { ...layer, paint } as LayerSpecification;
}

/** Night-blue map style: the OpenFreeMap `dark` style recolored, with labels in Inter. */
export function buildMapStyle(interUrl: string): StyleSpecification {
  const base = darkStyle as unknown as StyleSpecification;
  const layers = base.layers
    .filter((layer) => !REMOVED_LAYERS.test(layer.id))
    .map(restyleLayer);
  // Above the roads and below the place names.
  const firstPlace = layers.findIndex((layer) => layer.id.startsWith("place_"));
  layers.splice(firstPlace, 0, RAIL_LAYER);
  return { ...base, "font-faces": { [LABEL_FONT]: interUrl }, layers };
}
