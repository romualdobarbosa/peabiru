import { type HourTrips, TRAIL_BREAK } from "./decode";
import type { Segment } from "./timeline";

/**
 * The run was cut at its two edges, and the readings of a bus come some 30 s apart. For
 * this long, a bus stands at its first or last reading, so that the city does not empty
 * and fill again each time the replay goes around.
 */
const EDGE_SECONDS = 60;

/**
 * The buses on the map in a frame. The arrays are reused from frame to frame and are
 * longer than needed: only the first `count` buses count.
 */
export class BusFrame {
  count = 0;
  /** Longitude and latitude of each bus, one after the other. */
  positions = new Float32Array(0);
  /** Degrees clockwise from north. */
  headings = new Float32Array(0);
  /** RGBA of each bus. `paintBuses` fills it. */
  colors = new Uint8Array(0);
  /** The trip of each bus in the `HourTrips` of the hour. */
  trips = new Uint32Array(0);
  /** The last point that each bus went through, in the same `HourTrips`. */
  points = new Uint32Array(0);

  clear(): void {
    this.count = 0;
  }

  /**
   * Finds the buses of some trips at a time.
   *
   * @param range The first trip and the one after the last, from `tripRange`.
   * @param time Seconds since `time_origin`.
   * @param end The second in which the run ends.
   */
  update(trips: HourTrips, range: [number, number], time: number, end: number): void {
    const { tripStarts, positions, seconds, flags, headings } = trips;
    const [firstTrip, afterLastTrip] = range;
    this.#reserve(afterLastTrip - firstTrip);
    let count = 0;
    for (let trip = firstTrip; trip < afterLastTrip; trip++) {
      const begin = tripStarts[trip]!;
      const after = tripStarts[trip + 1]!;
      const began = seconds[begin]!;
      const ended = seconds[after - 1]!;
      if (time < began && began >= EDGE_SECONDS) continue;
      // The times are whole seconds, so the last one lasts until the next.
      if (time >= ended + 1 && ended < end - EDGE_SECONDS) continue;

      // The last point up to now. Of those in the same second, the last one.
      let point = begin;
      let beyond = after;
      while (beyond - point > 1) {
        const middle = (point + beyond) >>> 1;
        if (seconds[middle]! <= time) point = middle;
        else beyond = middle;
      }

      let lon = positions[point * 2]!;
      let lat = positions[point * 2 + 1]!;
      let heading = headings[point]!;
      const next = point + 1;
      // It waits at the point before a jump. It also waits at the first one, at the edge.
      if (next < after && !(flags[next]! & TRAIL_BREAK) && time >= seconds[point]!) {
        const share = (time - seconds[point]!) / (seconds[next]! - seconds[point]!);
        lon += (positions[next * 2]! - lon) * share;
        lat += (positions[next * 2 + 1]! - lat) * share;
        heading = headings[next]!;
      }
      this.positions[count * 2] = lon;
      this.positions[count * 2 + 1] = lat;
      this.headings[count] = heading;
      this.trips[count] = trip;
      this.points[count] = point;
      count++;
    }
    this.count = count;
  }

  /** Takes from another frame only the buses of some routes, with their colors. */
  keepRoutes(from: BusFrame, routes: HourTrips["routes"], wanted: readonly number[]): void {
    this.#reserve(from.trips.length);
    let count = 0;
    for (let bus = 0; bus < from.count; bus++) {
      const trip = from.trips[bus]!;
      if (!wanted.includes(routes[trip]!)) continue;
      this.positions[count * 2] = from.positions[bus * 2]!;
      this.positions[count * 2 + 1] = from.positions[bus * 2 + 1]!;
      this.headings[count] = from.headings[bus]!;
      for (let i = 0; i < 4; i++) this.colors[count * 4 + i] = from.colors[bus * 4 + i]!;
      this.trips[count] = trip;
      this.points[count] = from.points[bus]!;
      count++;
    }
    this.count = count;
  }

  #reserve(size: number): void {
    if (this.trips.length >= size) return;
    this.positions = new Float32Array(size * 2);
    this.headings = new Float32Array(size);
    this.colors = new Uint8Array(size * 4);
    this.trips = new Uint32Array(size);
    this.points = new Uint32Array(size);
  }
}

/**
 * Returns the trips of a part of an hour: the first, and the one after the last.
 *
 * The file has the trips of one part after those of the other. A trip that is in both
 * parts is there twice, so drawing the whole file could draw a bus twice. All the trips
 * of a part have a point in it or after it, so the part begins after the last trip that
 * ended before it.
 *
 * @param parts The parts that come from this file, in order.
 */
export function tripRange(
  { tripStarts, seconds }: HourTrips,
  parts: Pick<Segment, "start">[],
  part: number,
): [number, number] {
  const count = tripStarts.length - 1;
  const firstOf = (index: number): number => {
    if (index === 0) return 0;
    if (index === parts.length) return count;
    let trip = count;
    while (trip > 0 && seconds[tripStarts[trip]! - 1]! >= parts[index]!.start) trip--;
    return trip;
  };
  return [firstOf(part), firstOf(part + 1)];
}
