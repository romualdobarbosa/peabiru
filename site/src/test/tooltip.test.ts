import { describe, expect, it, vi } from "vitest";
import { BusFrame } from "../replay/buses";
import type { Route } from "../replay/routes";
import { describeBus, findAgain, nearestBus, placeTip, tripAt } from "../replay/tooltip";
import { type Point, makeTrips } from "./make-trips";

const LON = -46.65;
const LAT = -23.55;
const DEGREE_M = 111_195;
const TERMINAL = 1;
const ROUTES: Route[] = [{ route_id: "1012-10", direction_id: 0, headsign: "Jd. Monte Belo" }];

/** A point at some meters north of the beginning. */
const p = (second: number, meters: number, flags = 0): Point => [
  second,
  LON,
  LAT + meters / DEGREE_M,
  flags,
];

function frameOf(trips: ReturnType<typeof makeTrips>, time: number): BusFrame {
  const buses = new BusFrame();
  buses.update(trips, [0, trips.routes.length], time, 1_000_000);
  return buses;
}

describe("describeBus", () => {
  const tip = (row: Point[], time: number, routes: Route[] | null = ROUTES) => {
    const trips = makeTrips([row]);
    return describeBus(trips, 0, frameOf(trips, time).points[0]!, time, routes);
  };
  // 5 m/s, and then it stands.
  const running = [p(0, 0), p(600, 3000), p(10_000, 3000)];

  it("says the line, the destination and the speed that paints the bus", () => {
    expect(tip(running, 300)).toEqual({
      line: "Linha 1012-10",
      destination: "Sentido Jd. Monte Belo",
      terminal: "",
      speed: "18 km/h nos últimos 3 min",
      stopped: "",
    });
  });

  it("shows only the line when the destination is not known", () => {
    const unnamed = [{ ...ROUTES[0]!, headsign: null }];
    expect(tip(running, 300, unnamed)).toMatchObject({ line: "Linha 1012-10", destination: "" });
  });

  it("still shows the bus without the routes, or with one that is not there", () => {
    const expected = { line: "Ônibus", destination: "", speed: "18 km/h nos últimos 3 min" };
    expect(tip(running, 300, null)).toMatchObject(expected);
    expect(tip(running, 300, [])).toMatchObject(expected);
  });

  it("does not make up a speed", () => {
    expect(tip(running, 10).speed).toBe("Calculando velocidade");
  });

  it("says for how long it has been standing, in whole minutes that have passed", () => {
    expect(tip(running, 630).stopped).toBe("Parado há menos de 1 min");
    expect(tip(running, 660).stopped).toBe("Parado há 1 min");
    expect(tip(running, 779).stopped).toBe("Parado há 2 min");
    expect(tip(running, 600 + 3600).stopped).toBe("Parado há 1 h");
    expect(tip(running, 600 + 3900).stopped).toBe("Parado há 1 h 5 min");
  });

  it("says that it is the least when the file does not have the beginning of the stop", () => {
    const standing = [p(0, 0), p(600, 0), p(660, 600)];
    expect(tip(standing, 200.3).stopped).toBe("Parado há pelo menos 3 min");
    expect(tip(standing, 40).stopped).toBe("Parado");
    expect(tip(standing, 640).stopped).toBe("");
  });

  it("says that it is at the end of the line, without a speed", () => {
    const arriving = [p(0, 0), p(300, 1500, TERMINAL), p(900, 1500, TERMINAL)];
    expect(tip(arriving, 480)).toMatchObject({
      terminal: "Fim de linha/garagem",
      speed: "",
      stopped: "Parado há 3 min",
    });
    expect(tip(arriving, 200)).toMatchObject({ terminal: "Fim de linha/garagem", speed: "" });
  });
});

describe("nearestBus", () => {
  // One pixel for each thousandth of a degree, with north up.
  const map = {
    project: ([lon, lat]: [number, number]) => ({ x: (lon - LON) * 1000, y: (LAT - lat) * 1000 }),
    unproject: ([x, y]: [number, number]) => ({ lng: LON + x / 1000, lat: LAT - y / 1000 }),
  };
  const turned = {
    project: ([lon, lat]: [number, number]) => ({ x: (LAT - lat) * 1000, y: (LON - lon) * 1000 }),
    unproject: ([x, y]: [number, number]) => ({ lng: LON - y / 1000, lat: LAT - x / 1000 }),
  };
  const at = (x: number, y: number): Point[] => [
    [0, LON + x / 1000, LAT - y / 1000],
    [100, LON + x / 1000, LAT - y / 1000],
  ];
  const buses = frameOf(makeTrips([at(0, 0), at(6, 0), at(50, 50)]), 10);

  it("finds the closest one within the radius", () => {
    expect(nearestBus(buses, map, { x: 2, y: 1 }, 10)).toBe(0);
    expect(nearestBus(buses, map, { x: 4, y: 1 }, 10)).toBe(1);
    expect(nearestBus(buses, map, { x: 55, y: 55 }, 10)).toBe(2);
  });

  it("finds none beyond it, not even at the corners of the box", () => {
    expect(nearestBus(buses, map, { x: 25, y: 0 }, 10)).toBe(-1);
    expect(nearestBus(buses, map, { x: 58, y: 58 }, 10)).toBe(-1);
  });

  it("works with the map turned", () => {
    expect(nearestBus(buses, turned, { x: 50, y: -48 }, 10)).toBe(2);
    expect(nearestBus(buses, turned, { x: 50, y: 50 }, 10)).toBe(-1);
  });

  it("prefers a bus of the chosen line to a closer one, and takes that one if there is none", () => {
    const lit = new BusFrame();
    lit.keepRoutes(buses, Uint16Array.from([4, 9, 4]), [9]);
    expect(tripAt([lit, buses], map, { x: 0, y: 0 }, 10)).toBe(1);
    expect(tripAt([lit, buses], map, { x: 50, y: 50 }, 10)).toBe(2);
    expect(tripAt([buses], map, { x: 0, y: 0 }, 10)).toBe(0);
    expect(tripAt([lit, buses], map, { x: 25, y: 0 }, 10)).toBe(-1);
  });

  it("projects only the buses around the pointer", () => {
    const project = vi.fn(map.project);
    nearestBus(buses, { ...map, project }, { x: 50, y: 50 }, 10);
    expect(project).toHaveBeenCalledTimes(1);
  });

  it("ignores what is left in the arrays from a frame with more buses", () => {
    const fewer = new BusFrame();
    const trips = makeTrips([at(0, 0), at(50, 50)]);
    fewer.update(trips, [0, 2], 10, 1_000_000);
    fewer.update(trips, [0, 1], 10, 1_000_000);
    expect(nearestBus(fewer, map, { x: 50, y: 50 }, 10)).toBe(-1);
  });
});

describe("findAgain", () => {
  const TURN = 3600;
  const crossing = [p(3300, 0), p(3500, 500), p(3590, 900), p(3620, 1000), p(3700, 1500)];
  const other = [p(3500, 0), p(3700, 100)];
  const before = makeTrips([other.slice(0, 2), crossing.slice(0, 4)]);

  it("finds the same bus in the file of the next hour, under another index", () => {
    const after = makeTrips([crossing.slice(1), other]);
    expect(findAgain(frameOf(after, TURN), after, before, 1)).toBe(0);
    expect(findAgain(frameOf(after, TURN), after, before, 0)).toBe(1);
  });

  it("finds none if the trip is over, or if it is another line or another place", () => {
    const gone = makeTrips([other]);
    expect(findAgain(frameOf(gone, TURN), gone, before, 1)).toBe(-1);
    const anotherLine = makeTrips([crossing.slice(1)]);
    anotherLine.routes[0] = 7;
    expect(findAgain(frameOf(anotherLine, TURN), anotherLine, before, 1)).toBe(-1);
    const elsewhere = makeTrips([crossing.map(([s, lon, lat]): Point => [s, lon + 0.01, lat])]);
    expect(findAgain(frameOf(elsewhere, TURN), elsewhere, before, 1)).toBe(-1);
  });

  it("tells apart two buses of a line that meet at the turn", () => {
    const meeting = [p(3400, 2000), p(3590, 1100), p(3620, 1000), p(3700, 0)];
    const old = makeTrips([crossing.slice(0, 4), meeting.slice(0, 3)]);
    const after = makeTrips([crossing.slice(1), meeting]);
    expect(findAgain(frameOf(after, TURN), after, old, 0)).toBe(0);
    expect(findAgain(frameOf(after, TURN), after, old, 1)).toBe(1);
  });

  it("does not take a bus that is in the file but not on the map", () => {
    const after = makeTrips([crossing.slice(1)]);
    expect(findAgain(frameOf(after, 5000), after, before, 1)).toBe(-1);
  });
});

describe("placeTip", () => {
  const view = { left: 0, top: 0, right: 400, bottom: 300 };
  const size = { width: 100, height: 60 };

  it("goes to the right of the bus and below it", () => {
    expect(placeTip({ x: 100, y: 100 }, size, view)).toEqual({ x: 112, y: 112 });
  });

  it("goes to the other side at the right and at the bottom", () => {
    expect(placeTip({ x: 390, y: 290 }, size, view)).toEqual({ x: 278, y: 218 });
  });

  it("never leaves the screen, even when neither side has room", () => {
    const narrow = { left: 0, top: 0, right: 120, bottom: 80 };
    expect(placeTip({ x: 60, y: 40 }, size, narrow)).toEqual({ x: 8, y: 8 });
  });

  it("goes beside the legend instead of over it, or under it if there is no room", () => {
    const legend = { left: 250, top: 0, right: 400, bottom: 120 };
    expect(placeTip({ x: 200, y: 50 }, size, view, [legend])).toEqual({ x: 142, y: 62 });
    expect(placeTip({ x: 200, y: 110 }, size, view, [legend])).toEqual({ x: 212, y: 122 });
    expect(placeTip({ x: 60, y: 50 }, size, view, [legend])).toEqual({ x: 72, y: 62 });
    const wide = { left: 90, top: 0, right: 400, bottom: 120 };
    expect(placeTip({ x: 60, y: 50 }, size, view, [wide])).toEqual({ x: 72, y: 128 });
  });

  it("goes above a panel at the bottom, and beside one at the left", () => {
    const bottom = { left: 8, top: 200, right: 392, bottom: 292 };
    expect(placeTip({ x: 100, y: 180 }, size, view, [bottom])).toEqual({ x: 112, y: 132 });
    const left = { left: 8, top: 8, right: 200, bottom: 292 };
    expect(placeTip({ x: 295, y: 50 }, size, view, [left])).toEqual({ x: 208, y: 62 });
  });

  it("covers the legend before the panel when there is no room for both", () => {
    const panel = { left: 8, top: 150, right: 392, bottom: 292 };
    const legend = { left: 90, top: 8, right: 392, bottom: 130 };
    expect(placeTip({ x: 60, y: 140 }, size, view, [panel, legend])).toEqual({ x: 72, y: 82 });
  });

  it("stays out of the notch", () => {
    const safe = { left: 47, top: 0, right: 353, bottom: 279 };
    expect(placeTip({ x: 350, y: 270 }, size, safe)).toEqual({ x: 238, y: 198 });
    expect(placeTip({ x: 10, y: 100 }, size, safe)).toEqual({ x: 55, y: 112 });
  });
});
