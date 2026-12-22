import { describe, expect, it } from "vitest";
import { hourSlots, scaleTop, stepPath } from "../panel/chart-data";
import type { HourIndicators, Indicators } from "../replay/indicators";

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

describe("hourSlots", () => {
  it("has the hours of the day from 0h to 23h, each one once", () => {
    const slots = hourSlots(indicators({}), [speed]);
    expect(slots.map(({ hour }) => hour)).toEqual(Array.from({ length: 24 }, (_, i) => i));
    expect(slots[0]).toMatchObject({ from: 0, to: 1 / 24 });
    expect(slots[17]).toMatchObject({ from: 17 / 24, to: 18 / 24 });
    expect(slots[23]!.to).toBe(1);
  });

  it("keeps an hour without data as null, and a zero as zero", () => {
    const slots = hourSlots(indicators({ 3: 0, 14: 13.3 }), [speed, () => null]);
    expect(slots[14]!.values).toEqual([13.3, null]);
    expect(slots[3]!.values).toEqual([0, null]);
    expect(slots[2]!.values).toEqual([null, null]);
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
