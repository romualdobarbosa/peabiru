import type { HourIndicators, Indicators } from "../replay/indicators";
import type { Segment } from "../replay/timeline";

const SCALE_STEP = 5;

/** A part of the run in a chart, with its place on the time bar, from 0 to 1. */
export interface Slot {
  hour: number;
  from: number;
  to: number;
  /** One for each series. Null is an hour without data. */
  values: (number | null)[];
}

/**
 * Returns the hours in the order they play, so that a chart and the time bar line up.
 * The hour in which a run of 24 h begins and ends comes twice, with the same values.
 */
export function hourSlots(
  segments: Segment[],
  end: number,
  indicators: Indicators,
  series: ((hour: HourIndicators) => number | null)[],
): Slot[] {
  return segments.map((segment) => {
    const found = indicators.hours.find(({ hour }) => hour === segment.hour);
    return {
      hour: segment.hour,
      from: segment.start / end,
      to: segment.end / end,
      values: series.map((valueOf) => (found ? valueOf(found) : null)),
    };
  });
}

/** Returns the index of the slot at a position from 0 to 1. */
export function slotAt(slots: Slot[], position: number): number {
  return slots.findLastIndex(({ from }) => from <= position);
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
