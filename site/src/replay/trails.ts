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
  const pathStarts = [0];
  const pathTrips: number[] = [];
  const positions: number[] = [];
  const seconds: number[] = [];
  const colors: number[] = [];
  trails.pathTrips.forEach((trip, path) => {
    if (!isWanted(trip)) return;
    for (let i = trails.pathStarts[path]!; i < trails.pathStarts[path + 1]!; i++) {
      positions.push(trails.positions[i * 2]!, trails.positions[i * 2 + 1]!);
      seconds.push(trails.seconds[i]!);
      for (let j = i * 4; j < i * 4 + 4; j++) colors.push(trails.trailColors[j]!);
    }
    pathStarts.push(seconds.length);
    pathTrips.push(trip);
  });
  return {
    pathStarts: Uint32Array.from(pathStarts),
    pathTrips: Uint32Array.from(pathTrips),
    routes: trails.routes,
    positions: Float32Array.from(positions),
    seconds: Float32Array.from(seconds),
    trailColors: Uint8Array.from(colors),
  };
}
