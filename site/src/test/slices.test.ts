import { describe, expect, it } from "vitest";
import { SLICE_SECONDS, sliceOf, trailsOfSlice } from "../replay/slices";
import { TRAIL_SECONDS, type Trails } from "../replay/trails";
import { type Point, makeTrips } from "./make-trips";

const S = SLICE_SECONDS;
const p = (second: number, lon: number, flags = 0): Point => [second, lon, -23.5, flags];

/** A trip with a point every so many seconds, from one to another, that goes east. */
const moving = (from: number, to: number, every: number, lon = 0): Point[] =>
  Array.from({ length: (to - from) / every + 1 }, (_, i) => p(from + i * every, lon + i * 0.01));

/** What the layer needs to draw each stretch that shows at a time, neighbors included. */
function visibleAt(trails: Trails, time: number) {
  const { pathStarts, positions, seconds, trailColors } = trails;
  const stretches: unknown[] = [];
  for (let path = 0; path + 1 < pathStarts.length; path++) {
    const [begin, end] = [pathStarts[path]!, pathStarts[path + 1]!];
    const place = (i: number) =>
      i < begin || i >= end ? null : [...positions.subarray(i * 2, i * 2 + 2)];
    for (let i = begin; i + 1 < end; i++) {
      if (seconds[i]! > time || seconds[i + 1]! < time - TRAIL_SECONDS) continue;
      stretches.push({
        times: [seconds[i], seconds[i + 1]],
        places: [i - 1, i, i + 1, i + 2].map(place),
        color: [...trailColors.subarray(i * 4, i * 4 + 4)],
      });
    }
  }
  return stretches;
}

const pathsOf = ({ pathStarts, seconds }: Trails) =>
  [...pathStarts.slice(1)].map((end, path) => [...seconds.subarray(pathStarts[path], end)]);

describe("trailsOfSlice", () => {
  it("draws at each second the same as the whole hour, in the same order", () => {
    const trips = makeTrips([
      moving(0, 5 * S, 7.5),
      [p(3, 1), p(2.5 * S, 2), p(2.6 * S, 3, 2), p(4 * S, 4)], // Long stretches and a jump.
      moving(S - 1, S + 3, 1, 5),
      [p(2 * S, 6)],
      moving(S, 4 * S, 30, 7),
    ]);
    for (let time = 0; time < 6 * S; time++) {
      const slice = trailsOfSlice(trips, sliceOf(time));
      expect(visibleAt(slice, time)).toEqual(visibleAt(trips, time));
    }
  });

  it("leaves out what is far from its time", () => {
    const trips = makeTrips([moving(0, 20 * S, 10)]);
    const { seconds } = trailsOfSlice(trips, 10);
    // A stretch at each side of the time in which the slice shows.
    expect(seconds[0]).toBeGreaterThanOrEqual(10 * S - TRAIL_SECONDS - 20);
    expect(seconds.at(-1)).toBeLessThanOrEqual(11 * S + 20);
  });

  it("does not join a trail to the one after a jump, nor to another bus", () => {
    const trips = makeTrips([[p(0, 1), p(10, 2), p(20, 3, 2), p(30, 4)], [p(5, 5), p(15, 6)]]);
    expect(pathsOf(trailsOfSlice(trips, 0))).toEqual([[0, 10], [20, 30], [5, 15]]);
  });

  it("keeps a stretch shorter than the trail is wide, whose round end shows for longer", () => {
    // It trembles one meter in 100 s, so the end goes on for some hundreds of seconds.
    const trips = makeTrips([[p(0, 1), p(10, 1.01), p(110, 1.01001), p(115, 1.02), p(120, 1.03)], [p(900, 2)]]);
    const later = trailsOfSlice(trips, sliceOf(110 + TRAIL_SECONDS + S));
    expect(pathsOf(later)).toEqual([[0, 10, 110, 115]]);
  });

  it("is empty after the last trail has faded", () => {
    const trips = makeTrips([moving(0, 60, 10)]);
    expect([...trailsOfSlice(trips, 50).pathStarts]).toEqual([0]);
  });
});
