import { AT_TERMINAL, type HourTrips, TRAIL_BREAK } from "./decode";
import { DEGREE_M, RADIANS } from "./headings";

/** The speed of a bus is over the last 3 minutes. The file of each hour has that slack. */
export const WINDOW_SECONDS = 180;
/**
 * With less than this in the window there is no speed. It is about the time between two
 * readings of a bus, so a speed never comes from less than one movement.
 */
export const MIN_MEASURED_SECONDS = 30;
/** Slower than this between two points, the bus is standing. The reading trembles. */
const STOPPED_KMH = 2;
const MPS_TO_KMH = 3.6;

type Points = Pick<HourTrips, "tripStarts" | "positions" | "seconds" | "flags">;
type Measured = Pick<HourTrips, "tripStarts" | "seconds" | "measuredM" | "measuredSecs">;

/**
 * Adds up the meters and the seconds of each trip until each of its points, along them.
 *
 * Neither the distance nor the time counts in a jump, because nobody knows how the bus
 * went, nor in a stretch at an end of the line, which the speed of the city, in the gold,
 * leaves out too. So a bus that has just left the terminal is not slow for having stood
 * there.
 */
export function measureTrips({ tripStarts, positions, seconds, flags }: Points) {
  const measuredM = new Float32Array(seconds.length);
  const measuredSecs = new Float32Array(seconds.length);
  for (let trip = 0; trip + 1 < tripStarts.length; trip++) {
    let meters = 0;
    let secs = 0;
    for (let i = tripStarts[trip]! + 1; i < tripStarts[trip + 1]!; i++) {
      if (!(flags[i]! & TRAIL_BREAK) && !isTerminalStretch(flags, i - 1)) {
        meters += distanceM(positions, i - 1);
        secs += seconds[i]! - seconds[i - 1]!;
      }
      measuredM[i] = meters;
      measuredSecs[i] = secs;
    }
  }
  return { measuredM, measuredSecs };
}

/** Says if the stretch from a point to the next has one of them at an end of the line. */
export function isTerminalStretch(flags: Uint8Array, point: number): boolean {
  return ((flags[point]! | flags[point + 1]!) & AT_TERMINAL) !== 0;
}

/**
 * Returns the mean speed of a bus over the last 3 minutes, in km/h. It is the speed that
 * paints it, by the rules of `measureTrips`.
 *
 * It is null when less than `MIN_MEASURED_SECONDS` of those minutes count: at the
 * beginning of a trip, just after the terminal, inside it, or after a long jump.
 *
 * @param point The last point that the bus went through, as in `BusFrame.points`.
 */
export function windowSpeedKmh(
  trips: Measured,
  trip: number,
  point: number,
  time: number,
): number | null {
  const { tripStarts, seconds, measuredM, measuredSecs } = trips;
  const begin = tripStarts[trip]!;
  const last = tripStarts[trip + 1]! - 1;
  const from = time - WINDOW_SECONDS;
  let first = point;
  while (first > begin && seconds[first]! > from) first--;

  const share = shareAfter(seconds, point, last, time);
  const firstShare = shareAfter(seconds, first, last, from);
  const secs = valueAt(measuredSecs, point, share) - valueAt(measuredSecs, first, firstShare);
  if (secs < MIN_MEASURED_SECONDS) return null;
  const meters = valueAt(measuredM, point, share) - valueAt(measuredM, first, firstShare);
  return (meters / secs) * MPS_TO_KMH;
}

/**
 * Returns for how many seconds the bus has been standing, or zero if it moves. It counts
 * at the terminal too, but does not go back beyond a jump.
 *
 * It sees only the file of the hour. For a bus that was already standing 3 minutes before
 * the hour began, it is the least it can be.
 *
 * @param point The last point that the bus went through, as in `BusFrame.points`.
 */
export function stoppedSeconds(trips: Points, trip: number, point: number, time: number): number {
  const { tripStarts, seconds, flags } = trips;
  if (point + 1 < tripStarts[trip + 1]! && !stands(trips, point)) return 0;
  let since = point;
  while (since > tripStarts[trip]! && stands(trips, since - 1)) since--;
  return Math.max(time - seconds[since]!, 0);

  function stands({ positions }: Points, from: number): boolean {
    if (flags[from + 1]! & TRAIL_BREAK) return false;
    const secs = seconds[from + 1]! - seconds[from]!;
    return distanceM(positions, from) * MPS_TO_KMH <= STOPPED_KMH * secs;
  }
}

/** How much of the stretch after a point has passed, from 0 to 1. */
function shareAfter(seconds: Float32Array, point: number, last: number, time: number): number {
  const passed = time - seconds[point]!;
  if (point === last || passed <= 0) return 0;
  return passed / (seconds[point + 1]! - seconds[point]!);
}

function valueAt(sums: Float32Array, point: number, share: number): number {
  const value = sums[point]!;
  return share === 0 ? value : value + (sums[point + 1]! - value) * share;
}

/** The straight line from a point to the next. */
function distanceM(positions: Float32Array, from: number): number {
  const lat = positions[from * 2 + 1]!;
  const eastM = (positions[from * 2 + 2]! - positions[from * 2]!) * Math.cos(lat * RADIANS);
  return Math.hypot(eastM, positions[from * 2 + 3]! - lat) * DEGREE_M;
}
