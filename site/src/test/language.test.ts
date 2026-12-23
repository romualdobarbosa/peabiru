import { describe, expect, it } from "vitest";
import { languageOf, otherLanguage } from "../about/language";

describe("the language of the page", () => {
  it("is Portuguese unless the address asks for English", () => {
    expect(languageOf("")).toBe("pt");
    expect(languageOf("?lang=fr")).toBe("pt");
    expect(languageOf("?lang=en")).toBe("en");
  });

  it("switches both ways", () => {
    expect(otherLanguage("pt")).toBe("en");
    expect(otherLanguage("en")).toBe("pt");
  });
});
