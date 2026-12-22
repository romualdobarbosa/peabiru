import { describe, expect, it } from "vitest";
import { RunTime } from "../panel/run-time";

const HOUR = 3600;
const time_zone = "America/Sao_Paulo";
const sample = new RunTime({ time_origin: "2026-12-18T16:14:09Z", time_zone });
/** A run of 24 h from 17:05 in São Paulo. */
const day = new RunTime({ time_origin: "2026-12-21T20:05:00Z", time_zone });

describe("RunTime", () => {
  it("gives the time in São Paulo, and turns the minute at the right second", () => {
    expect(sample.clock(0)).toBe("13:14");
    expect(sample.clock(50.9)).toBe("13:14");
    expect(sample.clock(51)).toBe("13:15");
    expect(sample.clock(2751)).toBe("14:00");
  });

  it("gives the date, which changes at midnight in São Paulo", () => {
    const midnight = 6 * HOUR + 55 * 60;
    expect(sample.date(0)).toBe("sex, 18/12/2026");
    expect(day.clock(midnight - 1)).toBe("23:59");
    expect(day.date(midnight - 1)).toBe("seg, 21/12/2026");
    expect(day.clock(midnight)).toBe("00:00");
    expect(day.date(midnight)).toBe("ter, 22/12/2026");
    expect(day.clock(24 * HOUR)).toBe("17:05");
  });

  it("gives a time that can be read aloud", () => {
    expect(sample.spoken(2751 + 32 * 60)).toBe("14h32");
    expect(sample.spoken(2751)).toBe("14h");
    expect(day.spoken(6 * HOUR + 58 * 60)).toBe("0h03");
  });

  it("marks each hour of a short run", () => {
    expect(sample.ticks(7191)).toEqual([
      { hour: 14, position: 2751 / 7191 },
      { hour: 15, position: 6351 / 7191 },
    ]);
  });

  it("marks every six hours of a day that crosses midnight", () => {
    const ticks = day.ticks(24 * HOUR);
    expect(ticks.map(({ hour }) => hour)).toEqual([18, 0, 6, 12]);
    expect(ticks[0]!.position).toBeCloseTo(55 / 1440);
    expect(ticks[1]!.position).toBeCloseTo((6 * 60 + 55) / 1440);
  });
});
