import { describe, expect, it } from "vitest";
import { BusCount } from "../panel/bus-count";

/** What one panel shows for each of the counts, in order. */
function show(...counts: number[]): string[] {
  const busCount = new BusCount();
  return counts.map((count) => {
    const { hedge, value } = busCount.write(count);
    return `${hedge} ${value}`.trim();
  });
}

describe("BusCount", () => {
  it("begins at the closest hundred", () => {
    expect(show(8649)).toEqual(["cerca de 8.600"]);
    expect(show(8650)).toEqual(["cerca de 8.700"]);
  });

  it("does not alternate between two hundreds", () => {
    const texts = show(8700, 8749, 8751, 8749, 8770, 8651, 8649, 8630);
    expect(new Set(texts)).toEqual(new Set(["cerca de 8.700"]));
  });

  it("changes when the count goes more than 70 away, up and down", () => {
    expect(show(8700, 8771, 8730, 8729)).toEqual([
      "cerca de 8.700",
      "cerca de 8.800",
      "cerca de 8.800",
      "cerca de 8.700",
    ]);
  });

  it("gets to the right hundred at once after a jump", () => {
    expect(show(8700, 412, 12_045)).toEqual([
      "cerca de 8.700",
      "cerca de 400",
      "cerca de 12.000",
    ]);
  });

  it("does not round what is below a hundred", () => {
    expect(show(100, 99, 1, 100)).toEqual([
      "cerca de 100",
      "menos de 100",
      "menos de 100",
      "cerca de 100",
    ]);
    expect(show(8700, 40, 8700)).toEqual(["cerca de 8.700", "menos de 100", "cerca de 8.700"]);
  });

  it("writes zero as zero", () => {
    expect(show(0, 130, 0)).toEqual(["0", "cerca de 100", "0"]);
  });
});
