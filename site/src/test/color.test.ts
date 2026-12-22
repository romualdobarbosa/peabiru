import { describe, expect, it } from "vitest";
import { BusFrame } from "../replay/buses";
import { COLORS, paintBuses, speedColor } from "../replay/color";
import { type Point, makeTrips } from "./make-trips";

const CITY = 13.332; // 14h in the sample.
const DEGREE_M = 111_195;
const TERMINAL = 1;
const BREAK = 2;

/** Relative luminance, as WCAG defines it. */
function luminance([r, g, b]: readonly number[]): number {
  const [red, green, blue] = [r!, g!, b!].map((value) => {
    const share = value / 255;
    return share <= 0.04045 ? share / 12.92 : ((share + 0.055) / 1.055) ** 2.4;
  });
  return 0.2126 * red! + 0.7152 * green! + 0.0722 * blue!;
}

describe("speedColor", () => {
  it("is amber from the speed of the city up", () => {
    expect(speedColor(CITY, CITY)).toEqual(COLORS.flowing);
    expect(speedColor(60, CITY)).toEqual(COLORS.flowing);
    expect(speedColor(CITY - 0.5, CITY)).not.toEqual(COLORS.flowing);
  });

  it("is red-orange from half of it down", () => {
    expect(speedColor(CITY / 2, CITY)).toEqual(COLORS.slow);
    expect(speedColor(0, CITY)).toEqual(COLORS.slow);
    expect(speedColor(CITY / 2 + 0.5, CITY)).not.toEqual(COLORS.slow);
  });

  it("goes from one to the other getting brighter, for who does not see the hue", () => {
    const steps = Array.from({ length: 11 }, (_, i) => speedColor(CITY * (0.5 + i / 20), CITY));
    const brightness = steps.map(luminance);
    brightness.slice(1).forEach((value, i) => expect(value).toBeGreaterThan(brightness[i]!));
    expect(brightness[10]! / brightness[0]!).toBeGreaterThan(2);
  });

  it("is relative to the hour", () => {
    expect(speedColor(10, 10)).toEqual(COLORS.flowing);
    expect(speedColor(10, 20)).toEqual(COLORS.slow);
  });

  it("does not make up a color without the speed of the bus or of the city", () => {
    expect(speedColor(null, CITY)).toEqual(COLORS.unknown);
    expect(speedColor(10, null)).toEqual(COLORS.unknown);
    expect(speedColor(0, 0)).toEqual(COLORS.unknown);
  });
});

/** A point at some meters north of the beginning. */
const p = (second: number, meters: number, flags = 0): Point => [
  second,
  -46.65,
  -23.55 + meters / DEGREE_M,
  flags,
];

function paint(row: Point[], time: number, cityKmh: number | null = CITY): number[] {
  const trips = makeTrips([row], cityKmh);
  const buses = new BusFrame();
  buses.update(trips, [0, 1], time, 1_000_000);
  paintBuses(buses, trips, time, cityKmh);
  expect(buses.count).toBe(1);
  return [...buses.colors.subarray(0, 4)];
}

describe("paintBuses", () => {
  const line = [
    p(100, 0, TERMINAL),
    p(400, 0, TERMINAL),
    p(430, 300),
    p(500, 1000),
    p(800, 1010),
    p(830, 1300, TERMINAL),
    p(900, 1300, TERMINAL),
  ];

  it("gives the ends of the line a color of their own, however slow", () => {
    expect(paint(line, 300)).toEqual(COLORS.terminal);
    expect(paint(line, 860)).toEqual(COLORS.terminal);
    expect(paint(line, 300, null)).toEqual(COLORS.terminal);
  });

  it("takes a stretch with one of its points at the end as being there, as the gold", () => {
    expect(paint(line, 415)).toEqual(COLORS.terminal);
    expect(paint(line, 815)).toEqual(COLORS.terminal);
  });

  it("does not paint as slow a bus that has just left the terminal", () => {
    expect(paint(line, 440)).toEqual(COLORS.unknown);
    expect(paint(line, 480)).toEqual(COLORS.flowing);
    expect(paint(line, 790)).toEqual(COLORS.slow);
  });

  it("looks only at its own point while it waits for a jump", () => {
    const jumping = [p(100, 0), p(200, 1000), p(260, 9000, BREAK | TERMINAL)];
    expect(paint(jumping, 230)).toEqual(COLORS.flowing);
    expect(paint(jumping, 260)).toEqual(COLORS.terminal);
  });

  it("paints each bus of the frame", () => {
    const trips = makeTrips([[p(100, 0), p(200, 1000)], [p(100, 0), p(200, 0)]]);
    const buses = new BusFrame();
    buses.update(trips, [0, 2], 200, 1_000_000);
    paintBuses(buses, trips, 200, CITY);
    expect([...buses.colors.subarray(0, 8)]).toEqual([...COLORS.flowing, ...COLORS.slow]);
  });
});

describe("trailColors", () => {
  const colorsOf = (row: Point[], cityKmh: number | null = CITY) => {
    const { trailColors } = makeTrips([row], cityKmh);
    return row.map((_, i) => [...trailColors.subarray(i * 4, i * 4 + 4)]);
  };

  it("gives each point the color of the stretch that begins there", () => {
    const row = [p(0, 0, TERMINAL), p(60, 0), p(120, 0), p(300, 2000), p(400, 3000)];
    const [leaving, standing, ...running] = colorsOf(row);
    expect(leaving).toEqual(COLORS.terminal);
    expect(standing).toEqual(COLORS.slow);
    expect(running).toEqual([COLORS.flowing, COLORS.flowing, COLORS.flowing]);
  });

  it("has no color of speed in an hour without the speed of the city", () => {
    const colors = colorsOf([p(0, 0, TERMINAL), p(60, 0, TERMINAL), p(120, 900), p(200, 1800)], null);
    expect(colors).toEqual([COLORS.terminal, COLORS.terminal, COLORS.unknown, COLORS.unknown]);
  });
});
