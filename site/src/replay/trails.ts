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

/**
 * Copies the trails of the trips that ended just before the turn of the hour.
 *
 * The file of the next hour does not have those trips, so their trails, still fading,
 * would vanish at the turn.
 */
export function endedTrails(trips: HourTrips, turn: number): Trails {
  const pathStarts = [0];
  const positions: number[] = [];
  const seconds: number[] = [];
  const colors: number[] = [];
  for (let path = 0; path < trips.pathTrips.length; path++) {
    const trip = trips.pathTrips[path]!;
    const ended = trips.seconds[trips.tripStarts[trip + 1]! - 1]!;
    if (ended < turn - TRAIL_SECONDS || ended >= turn) continue;
    for (let i = trips.pathStarts[path]!; i < trips.pathStarts[path + 1]!; i++) {
      positions.push(trips.positions[i * 2]!, trips.positions[i * 2 + 1]!);
      seconds.push(trips.seconds[i]!);
      colors.push(...trips.trailColors.subarray(i * 4, i * 4 + 4));
    }
    pathStarts.push(seconds.length);
  }
  return {
    pathStarts: Uint32Array.from(pathStarts),
    positions: Float32Array.from(positions),
    seconds: Float32Array.from(seconds),
    trailColors: Uint8Array.from(colors),
  };
}
