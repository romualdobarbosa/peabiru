import { describe, expect, it } from "vitest";
import { seekByKey } from "../panel/seek-keys";

describe("seekByKey", () => {
  it("moves 5 minutes with the arrows and an hour with the page keys", () => {
    expect(seekByKey("ArrowRight", 1000, 86_400)).toBe(1300);
    expect(seekByKey("ArrowUp", 1000, 86_400)).toBe(1300);
    expect(seekByKey("ArrowLeft", 1000, 86_400)).toBe(700);
    expect(seekByKey("ArrowDown", 1000, 86_400)).toBe(700);
    expect(seekByKey("PageUp", 1000, 86_400)).toBe(4600);
    expect(seekByKey("PageDown", 5000, 86_400)).toBe(1400);
  });

  it("goes to the ends, and never past them", () => {
    expect(seekByKey("Home", 1000, 7191)).toBe(0);
    expect(seekByKey("End", 1000, 7191)).toBe(7190);
    expect(seekByKey("ArrowLeft", 100, 7191)).toBe(0);
    expect(seekByKey("PageUp", 7000, 7191)).toBe(7190);
  });

  it("leaves the other keys alone", () => {
    expect(seekByKey("Tab", 1000, 7191)).toBeNull();
  });
});
