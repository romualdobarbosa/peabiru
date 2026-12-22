import { describe, expect, it } from "vitest";
import { endedTrails, TRAIL_SECONDS, trailOpacity, trailsOfRoutes } from "../replay/trails";
import { type Point, makeTrips } from "./make-trips";

const p = (second: number, lon: number, flags = 0): Point => [second, lon, -23.5, flags];

describe("trailOpacity", () => {
  it("comes in little by little between zooms 13 and 14", () => {
    expect(trailOpacity(12)).toBe(0);
    expect(trailOpacity(13)).toBe(0);
    expect(trailOpacity(13.5)).toBeCloseTo(trailOpacity(14) / 2);
    expect(trailOpacity(14)).toBeGreaterThan(0.5);
    expect(trailOpacity(17)).toBe(trailOpacity(14));
  });
});

describe("endedTrails", () => {
  const TURN = 1000;

  it("keeps the trails that are still fading and that the next hour does not have", () => {
    const trips = makeTrips([
      [p(0, 1), p(TURN - TRAIL_SECONDS - 1, 2)], // Already faded.
      [p(900, 3), p(950, 4), p(980, 5, 2), p(990, 6)], // Over, with a jump.
      [p(900, 7), p(1010, 8)], // Goes on in the next hour.
      [p(995, 9)], // Over, with nothing to draw.
    ]);
    const ended = endedTrails(trips, TURN);
    expect([...ended.pathStarts]).toEqual([0, 2, 4, 5]);
    expect([...ended.seconds]).toEqual([900, 950, 980, 990, 995]);
    expect([...ended.positions].filter((_, i) => i % 2 === 0)).toEqual([3, 4, 5, 6, 9]);
    const from = (point: number) => [...trips.trailColors.subarray(point * 4, point * 4 + 4)];
    expect([...ended.trailColors]).toEqual([2, 3, 4, 5, 8].flatMap(from));
  });

  it("is empty when none is fading", () => {
    const ended = endedTrails(makeTrips([[p(0, 1), p(10, 2)]]), TURN);
    expect([...ended.pathStarts]).toEqual([0]);
  });
});

describe("trailsOfRoutes", () => {
  const row = (lon: number): Point[] => [p(900, lon), p(950, lon + 1, 2), p(980, lon + 2)];
  const lons = (trails: { positions: Float32Array }) =>
    [...trails.positions].filter((_, i) => i % 2 === 0);

  it("keeps the whole trails of both directions, with their colors", () => {
    const trips = makeTrips([row(1), row(11), row(21)]);
    trips.routes.set([7, 3, 8]);
    const lit = trailsOfRoutes(trips, [7, 8]);
    expect([...lit.pathStarts]).toEqual([0, 1, 3, 4, 6]);
    expect(lons(lit)).toEqual([1, 2, 3, 21, 22, 23]);
    expect([...lit.trailColors]).toEqual(
      [0, 1, 2, 6, 7, 8].flatMap((i) => [...trips.trailColors.subarray(i * 4, i * 4 + 4)]),
    );
  });

  it("finds them again in what is left of the hour before", () => {
    const trips = makeTrips([[p(0, 1)], row(11), row(21)]);
    trips.routes.set([7, 3, 7]);
    expect(lons(trailsOfRoutes(endedTrails(trips, 1000), [7]))).toEqual([21, 22, 23]);
  });

  it("is empty when the line does not run in the hour", () => {
    expect([...trailsOfRoutes(makeTrips([row(1)]), [5]).pathStarts]).toEqual([0]);
  });
});
