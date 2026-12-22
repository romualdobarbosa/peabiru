import { describe, expect, it } from "vitest";
import { endedTrails, TRAIL_SECONDS, trailOpacity } from "../replay/trails";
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
