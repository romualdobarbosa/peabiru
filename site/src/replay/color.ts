import type { BusFrame } from "./buses";
import { AT_TERMINAL, type HourTrips, TRAIL_BREAK } from "./decode";
import type { Slices } from "./slices";
import { isTerminalStretch, windowSpeedKmh } from "./speed";

type Rgba = readonly [red: number, green: number, blue: number, alpha: number];

/** The colors of the buses and of their trails. */
export const COLORS = {
  /** At the speed of the city in that hour, or above. #F5A524 */
  flowing: [245, 165, 36, 255],
  /** Below half of it. #E0452B */
  slow: [224, 69, 43, 255],
  /** At an end of the line, where it waits for its time to leave. #F3E7A1 */
  terminal: [243, 231, 161, 255],
  /** Without enough data to say. #9FB0C6 */
  unknown: [159, 176, 198, 255],
} as const satisfies Record<string, Rgba>;

/**
 * Returns the color of a speed, relative to the speed of the city in that hour. Between
 * half of it and the whole, the color goes from `slow` to `flowing`.
 */
export function speedColor(kmh: number | null, cityKmh: number | null): Rgba {
  const color = new Uint8Array(4);
  writeSpeedColor(color, 0, kmh, cityKmh);
  return [color[0]!, color[1]!, color[2]!, color[3]!];
}

/** Fills `buses.colors` for the frame that `buses` has. It does not allocate. */
export function paintBuses(
  buses: BusFrame,
  trips: HourTrips,
  time: number,
  cityKmh: number | null,
): void {
  for (let bus = 0; bus < buses.count; bus++) {
    const trip = buses.trips[bus]!;
    const point = buses.points[bus]!;
    if (isAtTerminal(trips, trip, point, time)) write(buses.colors, bus, COLORS.terminal);
    else writeSpeedColor(buses.colors, bus, windowSpeedKmh(trips, trip, point, time), cityKmh);
  }
}

/**
 * Says if a bus is at an end of the line, where it has the color of the terminal.
 *
 * @param point The last point that the bus went through, as in `BusFrame.points`.
 */
export function isAtTerminal(
  { tripStarts, seconds, flags }: HourTrips,
  trip: number,
  point: number,
  time: number,
): boolean {
  const isBetween =
    point + 1 < tripStarts[trip + 1]! &&
    !(flags[point + 1]! & TRAIL_BREAK) &&
    time > seconds[point]!;
  return isBetween ? isTerminalStretch(flags, point) : (flags[point]! & AT_TERMINAL) !== 0;
}

/**
 * Returns the RGBA of each point of the trails: the color that the bus had at the end of
 * the stretch that begins there, which is what `TripsLayer` paints with it.
 */
export function trailColorsOf(
  trips: Omit<HourTrips, "headings" | "trailColors" | keyof Slices>,
  cityKmh: number | null,
): Uint8Array<ArrayBuffer> {
  const { tripStarts, seconds, flags } = trips;
  const colors = new Uint8Array(seconds.length * 4);
  for (let trip = 0; trip + 1 < tripStarts.length; trip++) {
    const last = tripStarts[trip + 1]! - 1;
    for (let point = tripStarts[trip]!; point <= last; point++) {
      const end = Math.min(point + 1, last);
      if (flags[point]! & AT_TERMINAL || flags[end]! & AT_TERMINAL) {
        write(colors, point, COLORS.terminal);
      } else {
        writeSpeedColor(colors, point, windowSpeedKmh(trips, trip, end, seconds[end]!), cityKmh);
      }
    }
  }
  return colors;
}

function writeSpeedColor(
  colors: Uint8Array,
  index: number,
  kmh: number | null,
  cityKmh: number | null,
): void {
  if (kmh === null || !cityKmh) return write(colors, index, COLORS.unknown);
  const share = Math.min(Math.max((2 * kmh) / cityKmh - 1, 0), 1);
  const { slow, flowing } = COLORS;
  for (let i = 0; i < 4; i++) {
    colors[index * 4 + i] = Math.round(slow[i]! + (flowing[i]! - slow[i]!) * share);
  }
}

function write(colors: Uint8Array, index: number, color: Rgba): void {
  for (let i = 0; i < 4; i++) colors[index * 4 + i] = color[i]!;
}
