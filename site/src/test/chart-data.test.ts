import { describe, expect, it } from "vitest";
import { hourSlots, scaleTop, slotAt, stepPath } from "../panel/chart-data";
import type { HourIndicators, Indicators } from "../replay/indicators";
import { type Manifest, readTimeline } from "../replay/timeline";

const HOUR = 3600;

/** Speeds by hour of the day. The hours that are not given have no data. */
function indicators(speeds: Record<number, number>): Indicators {
  return {
    hours: Array.from({ length: 24 }, (_, hour) => ({
      hour,
      speed_kmh: speeds[hour] ?? null,
      corridor_speed_kmh: null,
      outside_corridor_speed_kmh: null,
      average_wait_secs: null,
      scheduled_wait_secs: null,
    })),
  };
}
const speed = (hour: HourIndicators) => hour.speed_kmh;

/** The manifest of a run of 24 h from 17:05, with the hour 17 in two parts. */
const dayManifest: Manifest = {
  time_zone: "America/Sao_Paulo",
  time_origin: "2026-12-21T20:05:00Z",
  bounds: { west: -46.85, south: -24.03, east: -46.34, north: -23.33 },
  files: Array.from({ length: 24 }, (_, hour) => {
    const start = ((hour - 17 + 24) % 24) * HOUR - 300;
    const whole = { start_secs: start, end_secs: start + HOUR };
    return {
      file: `trips-${hour}.bin.gz`,
      hour,
      intervals:
        hour === 17
          ? [
              { start_secs: 0, end_secs: HOUR - 300 },
              { start_secs: 24 * HOUR - 300, end_secs: 24 * HOUR },
            ]
          : [whole],
    };
  }),
};

describe("hourSlots", () => {
  it("puts the hours of a short run where they are on the time bar", () => {
    const segments = [
      { hour: 13, file: "13", start: 0, end: 25 },
      { hour: 14, file: "14", start: 25, end: 75 },
      { hour: 15, file: "15", start: 75, end: 100 },
    ];
    expect(hourSlots(segments, 100, indicators({ 13: 13.5, 14: 13.3 }), [speed])).toEqual([
      { hour: 13, from: 0, to: 0.25, values: [13.5] },
      { hour: 14, from: 0.25, to: 0.75, values: [13.3] },
      { hour: 15, from: 0.75, to: 1, values: [null] },
    ]);
  });

  it("begins a day at 17h, crosses midnight, and ends in the rest of the 17h", () => {
    const { segments, end } = readTimeline(dayManifest);
    const slots = hourSlots(segments, end, indicators({ 17: 11, 0: 20 }), [speed]);
    expect(slots.map(({ hour }) => hour)).toEqual([
      17, 18, 19, 20, 21, 22, 23, 0, 1, 2, 3, 4, 5, 6, 7, 8, 9, 10, 11, 12, 13, 14, 15, 16, 17,
    ]);
    expect(slots[0]).toEqual({ hour: 17, from: 0, to: 3300 / 86_400, values: [11] });
    expect(slots[7]!.values).toEqual([20]);
    expect(slots.at(-1)).toEqual({ hour: 17, from: 86_100 / 86_400, to: 1, values: [11] });
  });
});

describe("slotAt", () => {
  it("finds the part of the current hour, also for the hour that comes twice", () => {
    const { segments, end } = readTimeline(dayManifest);
    const slots = hourSlots(segments, end, indicators({}), [speed]);
    expect(slotAt(slots, 0)).toBe(0);
    expect(slotAt(slots, 3299 / end)).toBe(0);
    expect(slotAt(slots, 3300 / end)).toBe(1);
    expect(slotAt(slots, 86_100 / end)).toBe(24);
    expect(slotAt(slots, 1)).toBe(24);
  });
});

describe("scaleTop", () => {
  const slots = (...values: (number | null)[]) => [{ hour: 0, from: 0, to: 1, values }];

  it("is the next multiple of 5, from the largest of all the series", () => {
    expect(scaleTop(slots(13.3, 16.7))).toBe(20);
    expect(scaleTop(slots(15, null))).toBe(15);
  });

  it("does not divide by zero when nothing moved or there is no data", () => {
    expect(scaleTop(slots(0))).toBe(5);
    expect(scaleTop(slots(null))).toBe(5);
  });
});

describe("stepPath", () => {
  const slots = [
    { hour: 1, from: 0, to: 0.25, values: [10] },
    { hour: 2, from: 0.25, to: 0.5, values: [5] },
    { hour: 3, from: 0.5, to: 0.75, values: [null] },
    { hour: 4, from: 0.75, to: 1, values: [0] },
  ];

  it("holds the value for the hour, and leaves a gap where there is no data", () => {
    expect(stepPath(slots, 0, 20)).toBe("M0 50H25V75H50M75 100H100");
  });

  it("is empty when no hour has data", () => {
    expect(stepPath([slots[2]!], 0, 20)).toBe("");
  });
});
