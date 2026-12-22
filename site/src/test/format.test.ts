import { describe, expect, it } from "vitest";
import { formatCount, formatHour, formatMeasure, formatSpeed, ofHour } from "../panel/format";

describe("formatCount", () => {
  it("separates the thousands as in Brazil, from one digit up", () => {
    expect(formatCount(8632)).toBe("8.632");
    expect(formatCount(12_045)).toBe("12.045");
    expect(formatCount(0)).toBe("0");
  });
});

describe("formatMeasure", () => {
  it("has one decimal, a comma, and the unit", () => {
    expect(formatMeasure(13.332, "km/h")).toBe("13,3 km/h");
    expect(formatMeasure(823.556 / 60, "min")).toBe("13,7 min");
    expect(formatMeasure(12.96, "km/h")).toBe("13,0 km/h");
  });

  it("tells an hour without data from a zero", () => {
    expect(formatMeasure(null, "km/h")).toBe("sem dado");
    expect(formatMeasure(0, "km/h")).toBe("0,0 km/h");
  });
});

describe("formatHour", () => {
  it("writes the hour of the day", () => {
    expect(formatHour(0)).toBe("0h");
    expect(formatHour(17)).toBe("17h");
  });
});

describe("ofHour", () => {
  it("agrees with one hour and with many", () => {
    expect(ofHour(0)).toBe("da 0h");
    expect(ofHour(1)).toBe("da 1h");
    expect(ofHour(2)).toBe("das 2h");
    expect(ofHour(14)).toBe("das 14h");
  });
});

describe("formatSpeed", () => {
  it("says how much of the day passes in a second on the screen", () => {
    expect(formatSpeed(60)).toBe("Cada segundo na tela vale 1 minuto do dia");
    expect(formatSpeed(240)).toBe("Cada segundo na tela vale 4 minutos do dia");
    expect(formatSpeed(600)).toBe("Cada segundo na tela vale 10 minutos do dia");
  });
});
