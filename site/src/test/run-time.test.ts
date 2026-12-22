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

  it("turns the day at midnight in São Paulo", () => {
    const midnight = 6 * HOUR + 55 * 60;
    expect(day.clock(midnight - 1)).toBe("23:59");
    expect(day.clock(midnight)).toBe("00:00");
    expect(day.clock(24 * HOUR)).toBe("17:05");
  });

  it("gives the day of a run, or the two days if it goes past midnight", () => {
    const midnight = 6 * HOUR + 55 * 60;
    expect(sample.dates(7190)).toBe("em 18 de dezembro de 2026");
    expect(day.dates(midnight)).toBe("em 21 de dezembro de 2026");
    expect(day.dates(midnight + 1)).toBe("entre 21 e 22 de dezembro de 2026");
    expect(day.dates(24 * HOUR)).toBe("entre 21 e 22 de dezembro de 2026");
  });

  it("says the month and the year of both days when they are not the same", () => {
    const from = (time_origin: string) => new RunTime({ time_origin, time_zone }).dates(24 * HOUR);
    expect(from("2026-11-30T20:05:00Z")).toBe("entre 30 de novembro e 1º de dezembro de 2026");
    expect(from("2026-12-31T20:05:00Z")).toBe(
      "entre 31 de dezembro de 2026 e 1º de janeiro de 2027",
    );
  });

  it("gives a time that can be read aloud", () => {
    expect(sample.spoken(2751 + 32 * 60)).toBe("14h32");
    expect(sample.spoken(2751)).toBe("14h");
    expect(day.spoken(6 * HOUR + 58 * 60)).toBe("0h03");
  });

  it("does not turn the hour before its first second", () => {
    const beforeTurn = 2751 - 1e-8;
    const sample = new RunTime({
      time_origin: "2026-12-18T16:14:09Z",
      time_zone: "America/Sao_Paulo",
    });
    expect(sample.clock(beforeTurn)).toBe("13:59");
    expect(sample.minute(beforeTurn)).toBe(sample.minute(2751) - 1);
    expect(sample.clock(2751)).toBe("14:00");
  });
});
