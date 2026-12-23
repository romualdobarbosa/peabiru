import type { HourTrips } from "./decode";

/** How long a trail takes to fade, in seconds of the run. */
export const TRAIL_SECONDS = 75;
const TRAIL_OPACITY = 0.85;
export const FADE_IN_ZOOM = 13;
/** From here on it is the neighborhood view: whole trails, and buses with a shape. */
export const NEIGHBORHOOD_ZOOM = 14;

/** The part of `HourTrips` that draws the trails. */
export type Trails = Pick<HourTrips, "pathStarts" | "positions" | "seconds" | "trailColors">;

/** The city view has no trails. They come in little by little up to the neighborhood view. */
export function trailOpacity(zoom: number): number {
  const share = (zoom - FADE_IN_ZOOM) / (NEIGHBORHOOD_ZOOM - FADE_IN_ZOOM);
  return Math.min(Math.max(share, 0), 1) * TRAIL_OPACITY;
}

/** Trails, and what says of which route each one is. */
export type RouteTrails = Trails & Pick<HourTrips, "pathTrips" | "routes">;

/**
 * Copies the trails of the trips that ended just before the turn of the hour.
 *
 * The file of the next hour does not have those trips, so their trails, still fading,
 * would vanish at the turn.
 */
export function endedTrails(trips: HourTrips, turn: number): RouteTrails {
  return copyTrails(trips, (trip) => {
    const ended = trips.seconds[trips.tripStarts[trip + 1]! - 1]!;
    return ended >= turn - TRAIL_SECONDS && ended < turn;
  });
}

/** Copies the trails of some routes, which are drawn again over all the others. */
export function trailsOfRoutes(trails: RouteTrails, wanted: readonly number[]): RouteTrails {
  return copyTrails(trails, (trip) => wanted.includes(trails.routes[trip]!));
}

function copyTrails(trails: RouteTrails, isWanted: (trip: number) => boolean): RouteTrails {
  const runs: number[] = [];
  const pathTrips: number[] = [];
  trails.pathTrips.forEach((trip, path) => {
    if (!isWanted(trip)) return;
    runs.push(trails.pathStarts[path]!, trails.pathStarts[path + 1]!);
    pathTrips.push(trip);
  });
  return { ...copyRuns(trails, runs), pathTrips: Uint32Array.from(pathTrips), routes: trails.routes };
}

/** Copies some runs of points, each as a path: the first point and the one after the last. */
export function copyRuns(trails: Trails, runs: ArrayLike<number>): Trails {
  const pathStarts = new Uint32Array(runs.length / 2 + 1);
  for (let run = 0; run < pathStarts.length - 1; run++) {
    pathStarts[run + 1] = pathStarts[run]! + runs[run * 2 + 1]! - runs[run * 2]!;
  }
  const count = pathStarts.at(-1)!;
  const positions = new Float32Array(count * 2);
  const seconds = new Float32Array(count);
  // Each color at once, as a number, which is faster.
  const { buffer, byteOffset, length } = trails.trailColors;
  const allColors = new Uint32Array(buffer, byteOffset, length / 4);
  const colors = new Uint32Array(count);
  let to = 0;
  // Point by point: most runs are short, and a call for each would take longer.
  for (let run = 0; run < runs.length; run += 2) {
    for (let i = runs[run]!; i < runs[run + 1]!; i++, to++) {
      positions[to * 2] = trails.positions[i * 2]!;
      positions[to * 2 + 1] = trails.positions[i * 2 + 1]!;
      seconds[to] = trails.seconds[i]!;
      colors[to] = allColors[i]!;
    }
  }
  return { pathStarts, positions, seconds, trailColors: new Uint8Array(colors.buffer) };
}
