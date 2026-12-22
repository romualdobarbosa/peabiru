import { describe, expect, it } from "vitest";
import { MIN_MEASURED_SECONDS, stoppedSeconds, windowSpeedKmh } from "../replay/speed";
import { type Point, makeTrips } from "./make-trips";

const LAT = -23.55;
const DEGREE_M = 111_195;
const TERMINAL = 1;
const BREAK = 2;

/** A point at some meters north of the beginning. */
const p = (second: number, meters: number, flags = 0): Point => [
  second,
  -46.65,
  LAT + meters / DEGREE_M,
  flags,
];

/** The last point up to a time, as `BusFrame` finds it. */
const pointAt = (rows: Point[][], trip: number, time: number) => {
  const before = rows.slice(0, trip).flat().length;
  return before + Math.max(rows[trip]!.findLastIndex(([second]) => second <= time), 0);
};
const speed = (rows: Point[][], time: number, trip = 0) =>
  windowSpeedKmh(makeTrips(rows), trip, pointAt(rows, trip, time), time);
const stopped = (row: Point[], time: number) =>
  stoppedSeconds(makeTrips([row]), 0, pointAt([row], 0, time), time);

describe("windowSpeedKmh", () => {
  // 10 m/s for 100 s, then 5 m/s for 200 s.
  const slowing = [p(0, 0), p(100, 1000), p(200, 1500), p(300, 2000)];

  it("divides the distance along the points by the time, over the last 3 minutes", () => {
    expect(speed([slowing], 300)).toBeCloseTo(5 * 3.6, 0);
    // From 70 s to 250 s: 300 m, 500 m and 250 m.
    expect(speed([slowing], 250)).toBeCloseTo((1050 / 180) * 3.6, 0);
  });

  it("follows the turns, not the straight line", () => {
    const back = [p(0, 0), p(90, 900), p(180, 0)];
    expect(speed([back], 180)).toBeCloseTo(36, 0);
  });

  it("uses what there is at the beginning of a trip, from a minimum on", () => {
    expect(speed([slowing], 50)).toBeCloseTo(36, 0);
    expect(speed([slowing], MIN_MEASURED_SECONDS)).toBeCloseTo(36, 0);
    expect(speed([slowing], MIN_MEASURED_SECONDS - 1)).toBeNull();
    expect(speed([[p(0, 0)]], 0)).toBeNull();
  });

  it("counts neither the distance nor the time of a jump", () => {
    const jumping = [p(0, 0), p(60, 600), p(100, 9000, BREAK), p(160, 9600)];
    expect(speed([jumping], 80)).toBeCloseTo(36, 0);
    expect(speed([jumping], 160)).toBeCloseTo(36, 0);
    expect(speed([[p(0, 0), p(20, 200), p(200, 9000, BREAK)]], 200)).toBeNull();
  });

  it("does not count the stretches at the ends of the line, as the gold", () => {
    // It stood at the terminal, and then ran at 10 m/s.
    const leaving = [p(0, 0, TERMINAL), p(600, 0, TERMINAL), p(630, 300), p(690, 900)];
    expect(speed([leaving], 610)).toBeNull();
    expect(speed([leaving], 690)).toBeCloseTo(36, 0);
  });

  it("takes points in the same second, and does not mix the trips", () => {
    const rows = [[p(0, 0), p(100, 0)], [p(0, 0), p(50, 400), p(50, 500), p(100, 1000)]];
    expect(speed(rows, 100, 0)).toBe(0);
    expect(speed(rows, 100, 1)).toBeCloseTo(36, 0);
  });

  it("does not depend on where the file of the hour begins", () => {
    // The file brings the points of the last 180 s and the one before them.
    const whole = [p(0, 0), p(100, 700), p(200, 900), p(300, 1900), p(400, 2100)];
    expect(speed([whole.slice(1)], 300)).toBeCloseTo(speed([whole], 300)!, 3);
  });
});

describe("stoppedSeconds", () => {
  // The reading trembles a little while it stands.
  const standing = [p(0, 0), p(30, 300), p(60, 303), p(90, 300), p(120, 600)];

  it("counts from when it stopped moving", () => {
    expect(stopped(standing, 20)).toBe(0);
    expect(stopped(standing, 45)).toBe(15);
    expect(stopped(standing, 80)).toBe(50);
    expect(stopped(standing, 100)).toBe(0);
  });

  it("counts at the terminal too, but not across a jump", () => {
    expect(stopped([p(0, 0, TERMINAL), p(600, 0, TERMINAL)], 500)).toBe(500);
    expect(stopped([p(0, 0), p(60, 0), p(70, 9000, BREAK), p(130, 9000)], 100)).toBe(30);
    expect(stopped([p(0, 0), p(60, 0), p(70, 9000, BREAK)], 65)).toBe(0);
  });
});
