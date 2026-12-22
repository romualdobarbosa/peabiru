import type { Map as MapLibreMap } from "maplibre-gl";
import type { HourTrips } from "../replay/decode";
import type { Replay } from "../replay/replay";
import { NEIGHBORHOOD_ZOOM } from "../replay/trails";
import { type Box, type FreeBoxes, freeBoxes, type Padding } from "./free-space";

/** The map goes no nearer than this to show a line: about six turns of the wheel before the
 * dots become shapes. Who wants it nearer zooms in. */
export const LINE_MAX_ZOOM = NEIGHBORHOOD_ZOOM - 1;
/** Pixels between the line and what is around it. */
const MARGIN = 12;
/** To leave the legend out, the line may be drawn at half the size, and no less. */
const LEGEND_MAX_COST = 1;
const ZOOM_STEP = 0.05;
const MOVE_MS = 800;
/** Pixels of the whole world at zoom 0, in MapLibre. */
const WORLD_PX = 512;

/** What the camera keeps while it goes to the line. The angles are in degrees. */
export interface View {
  width: number;
  height: number;
  /** The padding that the map already has. Its center is in the middle of what that leaves. */
  padding: Padding;
  bearing: number;
  pitch: number;
  /** The vertical field of view. */
  fov: number;
}

export interface Camera {
  center: [lon: number, lat: number];
  zoom: number;
}

/**
 * Returns the points of all the trips of a line in the hour, as in `HourTrips.positions`.
 *
 * Every point counts: the readings are on the shape of the route (ADR 0012), so a bad one
 * does not leave it. The bus parked at the end of the line is often a trip of few points.
 */
export function pointsOfRoutes(
  { routes, tripStarts, positions }: Pick<HourTrips, "routes" | "tripStarts" | "positions">,
  wanted: readonly number[],
): number[] {
  const points: number[] = [];
  routes.forEach((route, trip) => {
    if (!wanted.includes(route)) return;
    for (let i = tripStarts[trip]! * 2; i < tripStarts[trip + 1]! * 2; i++) {
      points.push(positions[i]!);
    }
  });
  return points;
}

/**
 * Returns the camera that shows all the points as near as it can, up to `LINE_MAX_ZOOM`, or
 * null without points or without any room. It leaves the legend out if that does not make the
 * line too small.
 *
 * `fitBounds` of MapLibre is not enough: it gives up when the padding does not fit, adds it
 * to the one of the map, and does not see the pitch.
 */
export function cameraFor(
  points: readonly number[],
  { clear, whole }: FreeBoxes,
  view: View,
): Camera | null {
  if (points.length === 0) return null;
  const extent = extentOf(points, view.bearing);
  const nearestIn = (boxes: Box[]): Camera | undefined =>
    boxes
      .filter(hasRoom)
      .sort((a, b) => areaOf(b) - areaOf(a))
      .map((box) => fit(extent, inset(box), view))
      // It is stable: with the same zoom, the one in the larger box stays first.
      .sort((a, b) => b.zoom - a.zoom)[0];
  const best = nearestIn(clear);
  const nearest = nearestIn(whole);
  if (!nearest) return null;
  return best && best.zoom >= nearest.zoom - LEGEND_MAX_COST ? best : nearest;
}

function hasRoom({ left, top, right, bottom }: Box): boolean {
  return right > left && bottom > top;
}

function areaOf({ left, top, right, bottom }: Box): number {
  return (right - left) * (bottom - top);
}

/** Takes the margin out of the box, or less than it where that would leave nothing. */
function inset({ left, top, right, bottom }: Box): Box {
  const x = Math.min(MARGIN, (right - left) / 4);
  const y = Math.min(MARGIN, (bottom - top) / 4);
  return { left: left + x, top: top + y, right: right - x, bottom: bottom - y };
}

/** Turns a point the way that the map turns, or back. */
function turn(x: number, y: number, degrees: number): [x: number, y: number] {
  const angle = (degrees * Math.PI) / 180;
  const [cos, sin] = [Math.cos(angle), Math.sin(angle)];
  return [x * cos - y * sin, x * sin + y * cos];
}

/** The box around the points as the screen has them, in Mercator, with the world from 0 to 1. */
function extentOf(points: readonly number[], bearing: number): Box {
  const box = { left: Infinity, top: Infinity, right: -Infinity, bottom: -Infinity };
  for (let i = 0; i < points.length; i += 2) {
    const sin = Math.sin((points[i + 1]! * Math.PI) / 180);
    const [x, y] = turn(points[i]! / 360 + 0.5, 0.5 - Math.atanh(sin) / (2 * Math.PI), -bearing);
    box.left = Math.min(box.left, x);
    box.top = Math.min(box.top, y);
    box.right = Math.max(box.right, x);
    box.bottom = Math.max(box.bottom, y);
  }
  return box;
}

/** Puts the middle of the extent in the middle of the box, as near as it fits. */
function fit(extent: Box, box: Box, view: View): Camera {
  const { width, height, padding, pitch } = view;
  const tilt = (pitch * Math.PI) / 180;
  const [cos, sin] = [Math.cos(tilt), Math.sin(tilt)];
  /** From the camera to the center of the map, in pixels. */
  const distance = height / 2 / Math.tan((view.fov * Math.PI) / 360);
  // The box, from the center of the map.
  const centerX = (padding.left + width - padding.right) / 2;
  const centerY = (padding.top + height - padding.bottom) / 2;
  const [left, right] = [box.left - centerX, box.right - centerX];
  const [top, bottom] = [box.top - centerY, box.bottom - centerY];

  // Where on the ground its middle is, with the map tilted.
  const middleY = (top + bottom) / 2;
  const groundY = (middleY * distance) / (distance * cos + middleY * sin);
  const groundX = (((left + right) / 2) * (distance - groundY * sin)) / distance;

  const halfWidth = (extent.right - extent.left) / 2;
  const halfHeight = (extent.bottom - extent.top) / 2;
  /** Says if a corner of the extent is in the box. */
  const isIn = (x: number, y: number): boolean => {
    const depth = distance - y * sin;
    if (depth <= 0) return false;
    const [screenX, screenY] = [(x * distance) / depth, (y * cos * distance) / depth];
    // The half pixel is for the rounding.
    return (
      screenX >= left - 0.5 &&
      screenX <= right + 0.5 &&
      screenY >= top - 0.5 &&
      screenY <= bottom + 0.5
    );
  };
  const fits = (world: number): boolean =>
    [-halfWidth, halfWidth].every((x) =>
      [-halfHeight, halfHeight].every((y) => isIn(groundX + x * world, groundY + y * world)),
    );

  // Exact with the map flat. Tilted, what is near the bottom grows, and it takes some steps.
  const scale = Math.min((right - left) / halfWidth, (bottom - top) / halfHeight) / 2;
  let zoom = Math.min(Math.log2(scale / WORLD_PX), LINE_MAX_ZOOM);
  while (zoom > 0 && !fits(WORLD_PX * 2 ** zoom)) zoom -= ZOOM_STEP;

  const world = WORLD_PX * 2 ** zoom;
  const [x, y] = turn(
    (extent.left + extent.right) / 2 - groundX / world,
    (extent.top + extent.bottom) / 2 - groundY / world,
    view.bearing,
  );
  const lat = (Math.asin(Math.tanh((0.5 - y) * 2 * Math.PI)) * 180) / Math.PI;
  return { center: [(x - 0.5) * 360, lat], zoom };
}

/**
 * Returns the function that takes the map to a line, once for each call. If the hour is not
 * there yet it waits for it, unless the person moves the map before. With null it no longer
 * waits.
 */
export function startLineView(
  map: MapLibreMap,
  replay: Replay,
  { panelBox, legend }: { panelBox: () => Box; legend: HTMLElement },
): (routes: readonly number[] | null) => void {
  let awaited: readonly number[] | null = null;

  // Only what a person does has the event that began it. The wheel does not say it there.
  map.on("movestart", ({ originalEvent }) => {
    if (originalEvent) awaited = null;
  });
  map.on("wheel", () => {
    awaited = null;
  });

  // In a frame, and not at the choice, the panel already has its new texts.
  replay.onFrame(() => {
    if (!awaited || !replay.trips) return;
    const points = pointsOfRoutes(replay.trips, awaited);
    awaited = null;
    const { clientWidth: width, clientHeight: height } = map.getContainer();
    const boxes = freeBoxes(panelBox(), legend.getBoundingClientRect(), { width, height });
    const camera = cameraFor(points, boxes, {
      width,
      height,
      padding: { top: 0, right: 0, bottom: 0, left: 0, ...map.getPadding() },
      bearing: map.getBearing(),
      pitch: map.getPitch(),
      fov: map.getVerticalFieldOfView(),
    });
    // For who asks for less motion, MapLibre goes there at once.
    if (camera) map.easeTo({ ...camera, duration: MOVE_MS });
  });

  return (routes) => {
    awaited = routes;
  };
}
