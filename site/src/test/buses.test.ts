import { describe, expect, it } from "vitest";
import { BusFrame, tripRange } from "../replay/buses";
import { type Point, makeTrips } from "./make-trips";

const NO_END = 1_000_000;
const LON = -46.65;
const LAT = -23.55;

/** The longitudes, in thousandths of a degree east of LON, of the buses at a time. */
function at(rows: Point[][], time: number, end = NO_END) {
  const trips = makeTrips(rows);
  const frame = new BusFrame();
  frame.update(trips, [0, rows.length], time, end);
  const buses = [];
  for (let bus = 0; bus < frame.count; bus++) {
    buses.push({
      trip: frame.trips[bus],
      point: frame.points[bus],
      // Not -0, which toEqual tells from 0.
      east: Math.round((frame.positions[bus * 2]! - LON) * 1000) || 0,
      heading: Math.round(frame.headings[bus]!),
    });
  }
  return buses;
}
const east = (rows: Point[][], time: number, end?: number) => at(rows, time, end).map((b) => b.east);

const p = (second: number, thousandths: number, flags = 0): Point => [
  second,
  LON + thousandths / 1000,
  LAT,
  flags,
];

describe("BusFrame", () => {
  it("puts the bus between the two points, in proportion to the time", () => {
    const trip = [p(100, 0), p(110, 10), p(130, 30)];
    expect(at([trip], 105)).toEqual([{ trip: 0, point: 0, east: 5, heading: 90 }]);
    expect(at([trip], 110)).toEqual([{ trip: 0, point: 1, east: 10, heading: 90 }]);
    expect(east([trip], 125)).toEqual([25]);
  });

  it("leaves out the trips that have not begun or are over", () => {
    const rows = [[p(100, 0), p(110, 10)], [p(200, 20), p(210, 30)]];
    expect(at(rows, 99.9)).toEqual([]);
    expect(at(rows, 205).map((bus) => bus.trip)).toEqual([1]);
    // The times are whole seconds, so the bus is there during the whole last one.
    expect(east(rows, 110.9)).toEqual([10]);
    expect(at(rows, 111)).toEqual([]);
  });

  it("uses the last of the points in the same second", () => {
    const trip = [p(100, 0), p(110, 10), p(110, 12), p(110, 14), p(120, 24)];
    expect(east([trip], 110)).toEqual([14]);
    expect(east([trip], 115)).toEqual([19]);
    expect(east([[p(100, 0), p(100, 7)]], 100)).toEqual([7]);
  });

  it("waits at the point before a jump until the time of the next one", () => {
    const trip = [p(100, 0), p(110, 10), p(130, 900, 2), p(140, 890)];
    expect(at([trip], 129)).toEqual([{ trip: 0, point: 1, east: 10, heading: 90 }]);
    expect(at([trip], 130)).toEqual([{ trip: 0, point: 2, east: 900, heading: -90 }]);
  });

  it("shows a trip of one point during its second", () => {
    expect(east([[p(100, 3)]], 100.5)).toEqual([3]);
    expect(east([[p(100, 3)]], 101)).toEqual([]);
  });

  it("does not empty the city at the two edges of the run", () => {
    // The readings of a bus come some 30 s apart, so none is exactly at the edge.
    const rows = [[p(20, 0), p(40, 20)], [p(960, 0), p(970, 10)], [p(500, 0), p(800, 0)]];
    expect(east(rows, 0, 1000)).toEqual([0]);
    expect(east(rows, 999, 1000)).toEqual([10]);
    expect(east(rows, 850, 1000)).toEqual([]);
    expect(east(rows, 100, 1000)).toEqual([]);
  });

  it("reuses the arrays, and grows them for a bigger hour", () => {
    const frame = new BusFrame();
    const small = makeTrips([[p(0, 0), p(10, 10)]]);
    frame.update(small, [0, 1], 5, NO_END);
    const { positions } = frame;
    frame.update(small, [0, 1], 6, NO_END);
    expect(frame.positions).toBe(positions);
    const rows = Array.from({ length: 5000 }, (_, i) => [p(0, i), p(10, i)]);
    frame.update(makeTrips(rows), [0, 5000], 5, NO_END);
    expect(frame.count).toBe(5000);
    frame.clear();
    expect(frame.count).toBe(0);
  });
});

describe("tripRange", () => {
  // The hour in which a full day began: parts from 0 to 3300 and from 86100 to 86400.
  const FIRST = { start: 0, end: 3300 };
  const LAST = { start: 86_100, end: 86_400 };
  // It stood in the garage all day long, so it has no points in the middle.
  const garage: Point[] = [p(3000, 0), p(3100, 5), p(86_200, 5)];
  const rows = [
    [p(10, 0), p(50, 10)],
    garage,
    [p(3200, 0), p(3310, 10)],
    garage.slice(1),
    [p(86_110, 0), p(86_300, 10)],
  ];

  it("gives each part of the hour only its own trips", () => {
    const trips = makeTrips(rows);
    expect(tripRange(trips, [FIRST, LAST], 0)).toEqual([0, 3]);
    expect(tripRange(trips, [FIRST, LAST], 1)).toEqual([3, 5]);
  });

  it("so a bus that is in both is drawn once", () => {
    const trips = makeTrips(rows);
    const frame = new BusFrame();
    frame.update(trips, tripRange(trips, [FIRST, LAST], 0), 3150, 86_400);
    expect(frame.count).toBe(1);
    frame.update(trips, tripRange(trips, [FIRST, LAST], 1), 86_150, 86_400);
    expect([...frame.trips.subarray(0, frame.count)]).toEqual([3, 4]);
  });

  it("gives all the trips to an hour of one part", () => {
    expect(tripRange(makeTrips(rows.slice(0, 3)), [FIRST], 0)).toEqual([0, 3]);
  });
});

describe("keepRoutes", () => {
  const pick = (rows: Point[][], routes: number[], wanted: number[]) => {
    const trips = makeTrips(rows);
    trips.routes.set(routes);
    const all = new BusFrame();
    all.update(trips, [0, rows.length], 5, NO_END);
    all.colors.forEach((_, i) => (all.colors[i] = i));
    const lit = new BusFrame();
    lit.keepRoutes(all, trips.routes, wanted);
    return lit;
  };
  const rows = [0, 20, 40].map((from) => [p(0, from), p(10, from + 10)]);

  it("takes the buses of the line as they are in the frame", () => {
    const lit = pick(rows, [4, 9, 5], [4, 5]);
    expect(lit.count).toBe(2);
    expect([...lit.trips.subarray(0, 2)]).toEqual([0, 2]);
    expect([...lit.colors.subarray(0, 8)]).toEqual([0, 1, 2, 3, 8, 9, 10, 11]);
    expect(lit.positions[2]).toBeCloseTo(LON + 0.045);
    expect(lit.headings[1]).toBeCloseTo(90, 1);
  });

  it("finds the same route in another hour, where its trips have other places", () => {
    expect([...pick(rows, [9, 9, 4], [4]).trips.subarray(0, 1)]).toEqual([2]);
    expect(pick(rows, [9, 9, 9], [4]).count).toBe(0);
  });
});
