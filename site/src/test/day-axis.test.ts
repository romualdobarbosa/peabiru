import { describe, expect, it } from "vitest";
import { DayAxis } from "../panel/day-axis";

const HOUR = 3600;
const time_zone = "America/Sao_Paulo";
const at = (hour: number, minute = 0, second = 0) => hour * HOUR + minute * 60 + second;

/** The sample: from 13:14:09 to 15:14:00. */
const sample = new DayAxis({ time_origin: "2026-12-18T16:14:09Z", time_zone }, 7191);
/** From 17:05 to 17:05 of the next day. */
const day = new DayAxis({ time_origin: "2026-12-21T20:05:00Z", time_zone }, 24 * HOUR);
/** From 17:05 to 5:05, which leaves a hole in the middle of the day. */
const night = new DayAxis({ time_origin: "2026-12-21T20:05:00Z", time_zone }, 12 * HOUR);

describe("DayAxis.secondOfDay", () => {
  it("is the time of day in São Paulo", () => {
    expect(sample.secondOfDay(0)).toBe(at(13, 14, 9));
    expect(sample.secondOfDay(2751.5)).toBe(at(14) + 0.5);
  });

  it("goes from 24h to 0h at midnight, and does not leap where the loop closes", () => {
    const midnight = 6 * HOUR + 55 * 60;
    expect(day.secondOfDay(midnight - 1)).toBe(at(23, 59, 59));
    expect(day.secondOfDay(midnight)).toBe(0);
    expect(day.secondOfDay(24 * HOUR - 1)).toBe(at(17, 4, 59));
    expect(day.secondOfDay(0)).toBe(at(17, 5));
  });
});

describe("DayAxis.timeAt", () => {
  it("finds each time of day of a full run, on the right side of the loop", () => {
    expect(day.timeAt(at(17, 5))).toBe(0);
    expect(day.timeAt(at(17, 4, 59))).toBe(24 * HOUR - 1);
    expect(day.timeAt(0)).toBe(6 * HOUR + 55 * 60);
    for (let second = 0; second < 24 * HOUR; second += 977) {
      expect(day.secondOfDay(day.timeAt(second))).toBe(second);
    }
  });

  it("takes the first of the seconds that a run a bit longer than a day has twice", () => {
    const long = new DayAxis({ time_origin: "2026-12-21T20:05:00Z", time_zone }, 24 * HOUR + 30);
    expect(long.timeAt(at(17, 5))).toBe(0);
    expect(long.timeAt(at(17, 5, 20))).toBe(20);
    expect(long.timeAt(at(17, 4, 59))).toBe(24 * HOUR - 1);
  });

  it("keeps the ends of the bar inside the day", () => {
    expect(day.secondOfDay(day.timeAt(24 * HOUR))).toBe(at(23, 59, 59));
    expect(day.timeAt(-5)).toBe(day.timeAt(0));
  });

  it("goes to the closest time with data, as seen on the bar", () => {
    expect(sample.timeAt(at(14))).toBe(2751);
    expect(sample.timeAt(0)).toBe(0);
    expect(sample.timeAt(at(13, 14, 8))).toBe(0);
    expect(sample.timeAt(at(15, 14))).toBe(7190);
    expect(sample.timeAt(at(24))).toBe(7190);
    expect(night.timeAt(at(6))).toBe(12 * HOUR - 1);
    expect(night.timeAt(at(16))).toBe(0);
  });
});

describe("DayAxis.spans", () => {
  it("is where the run has data, from 0 to 1", () => {
    expect(sample.spans).toEqual([{ from: at(13, 14, 9) / 86_400, to: at(15, 14) / 86_400 }]);
    expect(night.spans).toEqual([
      { from: 0, to: at(5, 5) / 86_400 },
      { from: at(17, 5) / 86_400, to: 1 },
    ]);
  });

  it("is the whole bar for a full day", () => {
    expect(day.spans).toEqual([{ from: 0, to: 1 }]);
  });
});
