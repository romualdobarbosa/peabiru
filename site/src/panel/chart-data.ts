import type { HourIndicators, Indicators } from "../replay/indicators";

const SCALE_STEP = 5;

/** An hour of the day in a chart, with its place on the axis, from 0 (0h) to 1 (24h). */
export interface Slot {
  hour: number;
  from: number;
  to: number;
  /** One for each series. Null is an hour without data. */
  values: (number | null)[];
}

/** Returns the 24 hours of the day, on the same axis as the time bar. */
export function hourSlots(
  { hours }: Indicators,
  series: ((hour: HourIndicators) => number | null)[],
): Slot[] {
  return hours.map((hour, i) => ({
    hour: hour.hour,
    from: i / hours.length,
    to: (i + 1) / hours.length,
    values: series.map((valueOf) => valueOf(hour)),
  }));
}

/** Returns the top of the scale of a chart. The bottom is always zero. */
export function scaleTop(slots: Slot[]): number {
  const largest = Math.max(0, ...slots.flatMap(({ values }) => values.map((value) => value ?? 0)));
  return Math.max(1, Math.ceil(largest / SCALE_STEP)) * SCALE_STEP;
}

/** Returns the SVG path of a series in steps, in a box of 100 by 100. */
export function stepPath(slots: Slot[], series: number, top: number): string {
  let path = "";
  let isDrawing = false;
  for (const { from, to, values } of slots) {
    const value = values[series] ?? null;
    if (value !== null) {
      const y = round(100 - (100 * value) / top);
      path += isDrawing ? `V${y}` : `M${round(100 * from)} ${y}`;
      path += `H${round(100 * to)}`;
    }
    isDrawing = value !== null;
  }
  return path;
}

function round(value: number): number {
  return Math.round(value * 1000) / 1000;
}
