import { TRAIL_BREAK, type HourTrips } from "./decode";

export const RADIANS = Math.PI / 180;
export const DEGREE_M = 111_195;
/** Less than this between two points is the reading that trembles, not the bus that moves. */
const MIN_MOVE_M = 3;

type Moves = Pick<HourTrips, "tripStarts" | "positions" | "flags">;

/**
 * Returns the heading of the stretch that ends at each point, in degrees clockwise from
 * north, from -180 to 180.
 *
 * Where the bus did not move, or jumped, it keeps the one it had. Before the first
 * movement of a trip it has the one of that movement. A trip that never moves has zero.
 */
export function headingsOf(trips: Moves): Float32Array<ArrayBuffer> {
  const headings = new Float32Array(trips.flags.length);
  for (let trip = 0; trip + 1 < trips.tripStarts.length; trip++) fillTrip(headings, trips, trip);
  return headings;
}

/** A heading to put in some points: the first, and the one after the last. */
export interface Carried {
  begin: number;
  end: number;
  heading: number;
}

/** Corrects the hour that begins with what `headingsToCarry` found. */
export function carryHeadings(to: HourTrips, carried: Carried[]): void {
  for (const { begin, end, heading } of carried) to.headings.fill(heading, begin, end);
}

/**
 * Finds, in the hour that begins, the buses that stand at the turn and need a correction.
 *
 * Its file may not have the movement that took the bus there, so they would all turn at
 * once to where they go next. The bus is the same if the route, and the time and place
 * of its last point before the turn, are the same.
 *
 * It takes a few milliseconds, so do it before the turn.
 */
export function headingsToCarry(from: HourTrips, to: HourTrips, turn: number): Carried[] {
  /** The points of each route and second. They are almost always only one. */
  const known = new Map<number, number[]>();
  forEachCrossing(from, turn, (key, point) => {
    const points = known.get(key);
    if (points) points.push(point);
    else known.set(key, [point]);
  });
  const carried: Carried[] = [];
  forEachCrossing(to, turn, (key, point, trip) => {
    const same = known.get(key)?.findLast(
      (other) =>
        from.positions[other * 2] === to.positions[point * 2] &&
        from.positions[other * 2 + 1] === to.positions[point * 2 + 1],
    );
    if (same === undefined) return;
    const heading = from.headings[same]!;
    if (heading === to.headings[point]) return;
    // From its first movement on, the hour already has the right ones.
    const begin = to.tripStarts[trip]!;
    const after = to.tripStarts[trip + 1]!;
    const lonDegreeM = lonDegreeOf(to, begin);
    let end = begin + 1;
    while (end < after && moveHeading(to, end, lonDegreeM) === null) end++;
    carried.push({ begin, end, heading });
  });
  return carried;
}

/** More than the seconds of a run, so that route and second fit in one number. */
const KEY_SECONDS = 2 ** 17;

/** Calls back for each trip that goes on after the turn, with its last point before it. */
function forEachCrossing(
  { tripStarts, routes, seconds }: HourTrips,
  turn: number,
  callback: (key: number, point: number, trip: number) => void,
): void {
  for (let trip = 0; trip < routes.length; trip++) {
    let point = tripStarts[trip]!;
    let beyond = tripStarts[trip + 1]! - 1;
    if (seconds[point]! >= turn || seconds[beyond]! < turn) continue;
    while (beyond - point > 1) {
      const middle = (point + beyond) >>> 1;
      if (seconds[middle]! < turn) point = middle;
      else beyond = middle;
    }
    callback(routes[trip]! * KEY_SECONDS + seconds[point]!, point, trip);
  }
}

function fillTrip(headings: Float32Array, trips: Moves, trip: number): void {
  const begin = trips.tripStarts[trip]!;
  const end = trips.tripStarts[trip + 1]!;
  const lonDegreeM = lonDegreeOf(trips, begin);
  let heading: number | null = null;
  for (let i = begin + 1; i < end; i++) {
    const moved = moveHeading(trips, i, lonDegreeM);
    if (moved !== null) {
      if (heading === null) headings.fill(moved, begin, i);
      heading = moved;
    }
    headings[i] = heading ?? 0;
  }
}

/** The meters of a degree of longitude at the latitude of a point. */
function lonDegreeOf({ positions }: Moves, point: number): number {
  return DEGREE_M * Math.cos(positions[point * 2 + 1]! * RADIANS);
}

/** The heading of the stretch that ends at a point, or null if the bus did not move. */
function moveHeading({ positions, flags }: Moves, i: number, lonDegreeM: number): number | null {
  if (flags[i]! & TRAIL_BREAK) return null;
  const eastM = (positions[i * 2]! - positions[i * 2 - 2]!) * lonDegreeM;
  const northM = (positions[i * 2 + 1]! - positions[i * 2 - 1]!) * DEGREE_M;
  return Math.hypot(eastM, northM) < MIN_MOVE_M ? null : Math.atan2(eastM, northM) / RADIANS;
}
