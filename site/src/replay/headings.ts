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
  for (let trip = 0; trip + 1 < trips.tripStarts.length; trip++) {
    fillTrip(headings, trips, trip, null);
  }
  return headings;
}

/**
 * Corrects, in the hour that begins, the buses that stand at the turn.
 *
 * Its file may not have the movement that took the bus there, so they would all turn at
 * once to where they go next. The bus is the same if the route, and the time and place
 * of its last point before the turn, are the same.
 */
export function carryHeadings(from: HourTrips, to: HourTrips, turn: number): void {
  const known = new Map<string, number>();
  forEachCrossing(from, turn, (key, point) => known.set(key, from.headings[point]!));
  forEachCrossing(to, turn, (key, point, trip) => {
    const heading = known.get(key);
    if (heading === undefined || heading === to.headings[point]) return;
    fillTrip(to.headings, to, trip, heading);
  });
}

/** Calls back for each trip that goes on after the turn, with its last point before it. */
function forEachCrossing(
  { tripStarts, routes, positions, seconds }: HourTrips,
  turn: number,
  callback: (key: string, point: number, trip: number) => void,
): void {
  for (let trip = 0; trip < routes.length; trip++) {
    const begin = tripStarts[trip]!;
    let point = tripStarts[trip + 1]! - 1;
    if (seconds[begin]! >= turn || seconds[point]! < turn) continue;
    while (seconds[point]! >= turn) point--;
    const place = `${positions[point * 2]} ${positions[point * 2 + 1]}`;
    callback(`${routes[trip]} ${seconds[point]} ${place}`, point, trip);
  }
}

/** Fills the headings of a trip, from the one it had before its first point, if known. */
function fillTrip(
  headings: Float32Array,
  { tripStarts, positions, flags }: Moves,
  trip: number,
  initial: number | null,
): void {
  const begin = tripStarts[trip]!;
  const end = tripStarts[trip + 1]!;
  const lonDegreeM = DEGREE_M * Math.cos(positions[begin * 2 + 1]! * RADIANS);
  let heading = initial;
  headings[begin] = initial ?? 0;
  for (let i = begin + 1; i < end; i++) {
    const eastM = (positions[i * 2]! - positions[i * 2 - 2]!) * lonDegreeM;
    const northM = (positions[i * 2 + 1]! - positions[i * 2 - 1]!) * DEGREE_M;
    if (!(flags[i]! & TRAIL_BREAK) && Math.hypot(eastM, northM) >= MIN_MOVE_M) {
      const isFirst = heading === null;
      heading = Math.atan2(eastM, northM) / RADIANS;
      if (isFirst) headings.fill(heading, begin, i);
    }
    headings[i] = heading ?? 0;
  }
}
