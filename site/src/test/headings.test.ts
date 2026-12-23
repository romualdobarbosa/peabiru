import { describe, expect, it } from "vitest";
import { carryHeadings, headingsToCarry } from "../replay/headings";
import { type Point, makeTrips } from "./make-trips";

const LON = -46.65;
const LAT = -23.55;
const STEP = 0.001; // About 100 m.

const headings = (...rows: Point[][]) => [...makeTrips(rows).headings].map(Math.round);

describe("headingsOf", () => {
  it("gives each point the heading of the stretch that ends there, clockwise from north", () => {
    const trip: Point[] = [
      [0, LON, LAT],
      [10, LON, LAT + STEP],
      [20, LON + STEP, LAT + STEP],
      [30, LON + STEP, LAT],
      [40, LON, LAT],
    ];
    expect(headings(trip)).toEqual([0, 0, 90, 180, -90]);
  });

  it("corrects the longitude, which is shorter than the latitude here", () => {
    const trip: Point[] = [[0, LON, LAT], [10, LON + STEP / Math.cos((LAT * Math.PI) / 180), LAT + STEP]];
    expect(headings(trip)).toEqual([45, 45]);
  });

  it("keeps the last heading while the bus stands, even if the reading trembles", () => {
    const trip: Point[] = [
      [0, LON, LAT],
      [10, LON + STEP, LAT],
      [20, LON + STEP, LAT],
      [30, LON + STEP, LAT + 0.00001],
    ];
    expect(headings(trip)).toEqual([90, 90, 90, 90]);
  });

  it("does not turn the bus to where it jumped", () => {
    const trip: Point[] = [
      [0, LON, LAT],
      [10, LON + STEP, LAT],
      [20, LON, LAT + 0.05, 2],
      [30, LON, LAT + 0.05 - STEP],
    ];
    expect(headings(trip)).toEqual([90, 90, 90, 180]);
  });

  it("points a bus that begins standing to where it will go", () => {
    const trip: Point[] = [[0, LON, LAT], [10, LON, LAT], [20, LON, LAT - STEP]];
    expect(headings(trip)).toEqual([180, 180, 180]);
  });

  it("does not mix the trips, and leaves one that never moves at zero", () => {
    const moving: Point[] = [[0, LON, LAT], [10, LON + STEP, LAT]];
    expect(headings(moving, [[5, LON, LAT]], moving)).toEqual([90, 90, 0, 90, 90]);
  });
});

describe("carryHeadings", () => {
  const TURN = 3600;
  // It came from the west, stood for 10 minutes and left to the north after the turn.
  const stand: Point[] = [
    [3100, LON, LAT],
    [3600, LON, LAT],
    [3700, LON, LAT + STEP],
    [3800, LON + STEP, LAT + STEP],
  ];
  const before = () => makeTrips([[[3000, LON - STEP, LAT], ...stand.slice(0, 2)]]);

  it("keeps a bus that stands at the turn pointing to where it was", () => {
    const after = makeTrips([[[3500, LON, LAT + 0.1], [3650, LON, LAT + 0.2]], stand]);
    expect([...after.headings].slice(2).map(Math.round)).toEqual([0, 0, 0, 90]);
    carryHeadings(after, headingsToCarry(before(), after, TURN));
    expect([...after.headings].map(Math.round)).toEqual([0, 0, 90, 90, 0, 90]);
  });

  it("does not take the heading of another route, nor of another place", () => {
    const after = makeTrips([stand, stand.map(([s, lon, lat]): Point => [s, lon + 0.01, lat])]);
    after.routes[0] = 5;
    const headings = [...after.headings];
    carryHeadings(after, headingsToCarry(before(), after, TURN));
    expect([...after.headings]).toEqual(headings);
  });

  it("changes nothing until it is told to", () => {
    const after = makeTrips([stand]);
    const headings = [...after.headings];
    headingsToCarry(before(), after, TURN);
    expect([...after.headings]).toEqual(headings);
  });

  it("tells apart two buses of a route at the same second", () => {
    const other = stand.map(([s, lon, lat]): Point => [s, lon + 0.01, lat]);
    const from = makeTrips([
      [[3000, LON - STEP, LAT], ...stand.slice(0, 2)],
      [[3000, LON + 0.01, LAT + STEP], ...other.slice(0, 2)],
    ]);
    const after = makeTrips([other, stand]);
    carryHeadings(after, headingsToCarry(from, after, TURN));
    expect([...after.headings].map(Math.round)).toEqual([180, 180, 0, 90, 90, 90, 0, 90]);
  });
});
