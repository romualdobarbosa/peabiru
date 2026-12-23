/**
 * Cuts the trails of an hour in slices of time. The layer draws all that it gets, at every
 * frame, even what is too old or yet to come. So it gets only the slice that is playing.
 */

import type { HourTrips } from "./decode";
import { DEGREE_M, RADIANS } from "./headings";
import { copyRuns, TRAIL_SECONDS, type Trails } from "./trails";

/** Shorter slices have less to draw, but at 600x this one already lasts only 0.2 s. */
export const SLICE_SECONDS = 120;
/**
 * More than half the width of a trail, in meters, at the zoom where they come in. The
 * round end of a stretch goes this far beyond it, and the time of the trail goes along.
 */
const ROUND_END_M = 5;

/** What each slice draws, as runs of points of the hour. It takes much less than copies. */
export interface Slices {
  /** First run of each slice, and the number of runs at the end. The first is second 0. */
  sliceStarts: Uint32Array<ArrayBuffer>;
  /** First point of each run and the one after its last, one after the other. */
  sliceRuns: Uint32Array<ArrayBuffer>;
}

/** The slice that has a second of the run. */
export function sliceOf(time: number): number {
  return Math.floor(time / SLICE_SECONDS);
}

/** Finds the slices of an hour. It goes through all the points, so do it in the worker. */
export function sliceTrails({ pathStarts, positions, seconds }: Omit<Trails, "trailColors">): Slices {
  const last = seconds.reduce((latest, second) => Math.max(latest, second), 0);
  const count = sliceOf(last + TRAIL_SECONDS) + 1;
  const runs = Array.from({ length: count }, (): number[] => []);
  for (let path = 0; path + 1 < pathStarts.length; path++) {
    const begin = pathStarts[path]!;
    const end = pathStarts[path + 1]!;
    const lonDegreeM = DEGREE_M * Math.cos(positions[begin * 2 + 1]! * RADIANS);
    for (let i = begin; i + 1 < end; i++) {
      const from = seconds[i]!;
      const to = seconds[i + 1]!;
      const eastM = (positions[i * 2 + 2]! - positions[i * 2]!) * lonDegreeM;
      const northM = (positions[i * 2 + 3]! - positions[i * 2 + 1]!) * DEGREE_M;
      const meters = Math.hypot(eastM, northM);
      // A stretch of no length is not drawn at all.
      const beyond = meters && ((to - from) * ROUND_END_M) / meters;
      const firstSlice = Math.max(sliceOf(from - beyond), 0);
      const lastSlice = Math.min(sliceOf(to + TRAIL_SECONDS + beyond), count - 1);
      // With a stretch more at each side, because the corners take their shape from it.
      const first = Math.max(i - 1, begin);
      const after = Math.min(i + 3, end);
      for (let slice = firstSlice; slice <= lastSlice; slice++) {
        const own = runs[slice]!;
        const lastAfter = own.length ? own[own.length - 1]! : -1;
        // In the same path, and with no point between them, it is the same run.
        if (lastAfter > begin && first <= lastAfter) own[own.length - 1] = after;
        else own.push(first, after);
      }
    }
  }
  const sliceStarts = new Uint32Array(count + 1);
  runs.forEach((own, slice) => (sliceStarts[slice + 1] = sliceStarts[slice]! + own.length / 2));
  const sliceRuns = new Uint32Array(sliceStarts[count]! * 2);
  runs.forEach((own, slice) => sliceRuns.set(own, sliceStarts[slice]! * 2));
  return { sliceStarts, sliceRuns };
}

/** Copies what a slice draws. It draws the same as the whole hour, at any time in it. */
export function trailsOfSlice(trips: HourTrips, slice: number): Trails {
  const { sliceStarts, sliceRuns } = trips;
  const [first, after] = [sliceStarts[slice] ?? 0, sliceStarts[slice + 1] ?? 0];
  return copyRuns(trips, sliceRuns.subarray(first * 2, after * 2));
}
