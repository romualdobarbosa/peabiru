import { describe, expect, it } from "vitest";
import { isInside, paddingFor } from "../panel/free-space";

describe("paddingFor", () => {
  it("leaves the left to the panel of a computer", () => {
    const panel = { left: 16, top: 16, right: 352, bottom: 330 };
    expect(paddingFor(panel, { width: 1600, height: 900 })).toEqual({
      top: 0,
      right: 0,
      bottom: 0,
      left: 352,
    });
  });

  it("leaves the bottom to the panel of a phone", () => {
    const panel = { left: 8, top: 540, right: 382, bottom: 836 };
    expect(paddingFor(panel, { width: 390, height: 844 })).toEqual({
      top: 0,
      right: 0,
      bottom: 304,
      left: 0,
    });
  });

  it("leaves the left to the panel of a phone lying down", () => {
    const panel = { left: 8, top: 80, right: 352, bottom: 382 };
    expect(paddingFor(panel, { width: 844, height: 390 })).toMatchObject({ left: 352, bottom: 0 });
  });
});

describe("isInside", () => {
  it("says if a point is in the box", () => {
    const box = { left: 10, top: 20, right: 30, bottom: 40 };
    expect(isInside({ x: 20, y: 30 }, box)).toBe(true);
    expect(isInside({ x: 5, y: 30 }, box)).toBe(false);
    expect(isInside({ x: 20, y: 41 }, box)).toBe(false);
  });
});
