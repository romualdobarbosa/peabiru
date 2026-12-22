import { describe, expect, it } from "vitest";
import { sectionAfter } from "../panel/sections";

describe("sectionAfter", () => {
  it("opens a section when all are closed", () => {
    expect(sectionAfter("about", null)).toBe("about");
  });

  it("closes the one that is open", () => {
    expect(sectionAfter("about", "about")).toBeNull();
  });

  it("changes one for the other, so that only one is open", () => {
    expect(sectionAfter("statistics", "about")).toBe("statistics");
  });
});
