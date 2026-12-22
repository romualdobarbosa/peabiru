import { describe, expect, it } from "vitest";
import { foundText, lineCountText, lineNoteText } from "../panel/search";

describe("the texts of the search", () => {
  it("give the real number of buses, and say when there is none", () => {
    expect(lineCountText(12)).toBe("12 ônibus da linha rodando agora");
    expect(lineCountText(0)).toBe("Nenhum ônibus da linha rodando agora");
    expect(lineNoteText("8700-10", 1)).toBe("Linha 8700-10 em destaque, 1 ônibus");
    expect(lineNoteText("8700-10", 0)).toBe("Linha 8700-10 em destaque, nenhum ônibus");
  });

  it("count the lines that were found", () => {
    expect([0, 1, 20].map(foundText)).toEqual([
      "Nenhuma linha encontrada",
      "1 linha encontrada",
      "20 linhas encontradas",
    ]);
  });
});
