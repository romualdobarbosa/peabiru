import { describe, expect, it } from "vitest";
import { createLineSearch, groupLines, wordsOf } from "../panel/line-search";
import type { Route } from "../replay/routes";

const both = (id: string, there: string | null, back: string | null): Route[] => [
  { route_id: id, direction_id: 0, headsign: there },
  { route_id: id, direction_id: 1, headsign: back },
];

const routes = [
  ...both("6012-10", "Jd. Ângela", "Term. Sto. Amaro"),
  ...both("6082-10", "Conexão Terminais", "Conexão Terminais"),
  ...both("637A-10", "Pinheiros", "Term. Jd. Ângela"),
  ...both("6812-10", "Jd. Angela", "Term. Campo Limpo"),
  ...both("8700-10", "Term. Campo Limpo", "Pça. Ramos"),
  ...both("8700-21", null, null),
  ...both("8009-10", "Metrô Vila Madalena", "Cid. D'Abril 3ª Gleba"),
];
const search = createLineSearch(groupLines(routes));
const ids = (text: string) => search(text).map(({ id }) => id);

describe("wordsOf", () => {
  it("leaves out case, accents and punctuation", () => {
    expect(wordsOf(" Pça. D'Abril/3ª  GLEBA ")).toEqual(["pca", "d", "abril", "3a", "gleba"]);
    expect(wordsOf(" .-")).toEqual([]);
  });
});

describe("groupLines", () => {
  const lines = groupLines(routes);

  it("puts the two directions of a line together", () => {
    expect(lines).toHaveLength(7);
    expect(lines[4]).toEqual({
      id: "8700-10",
      headsigns: ["Term. Campo Limpo", "Pça. Ramos"],
      routes: [8, 9],
    });
  });

  it("writes only once a destination that repeats, and none that the gold lacks", () => {
    expect(lines[1]).toMatchObject({ headsigns: ["Conexão Terminais"], routes: [2, 3] });
    expect(lines[5]).toMatchObject({ headsigns: [], routes: [10, 11] });
  });
});

describe("the search of lines", () => {
  it("finds by the beginning of the number, however it is written", () => {
    expect(ids("8700")).toEqual(["8700-10", "8700-21"]);
    for (const text of ["8700-10", "8700 10", "870010"]) expect(ids(text)).toEqual(["8700-10"]);
    expect(ids("637a")).toEqual(["637A-10"]);
    expect(ids("700")).toEqual([]);
  });

  it("finds by destination without accents, case or periods", () => {
    for (const text of ["jd angela", "Jd. Ângela", "JD.ANGELA", "jd ang"]) {
      expect(ids(text)).toEqual(["6012-10", "6812-10", "637A-10"]);
    }
  });

  it("takes the words in any order, also from both destinations and the number", () => {
    expect(ids("limpo campo")).toEqual(["6812-10", "8700-10"]);
    expect(ids("limpo ramos")).toEqual(["8700-10"]);
    expect(ids("6012 angela")).toEqual(["6012-10"]);
    expect(ids("limpo pinheiros")).toEqual([]);
  });

  it("takes short words written whole, also while they are being written, and the reverse", () => {
    for (const text of ["jard", "jardim angela"]) expect(ids(text)).toContain("6012-10");
    expect(ids("santo amaro")).toEqual(["6012-10"]);
    expect(ids("vl madalena")).toEqual(["8009-10"]);
  });

  it("puts the numbers before the destinations", () => {
    const mixed = createLineSearch(
      groupLines([...both("1001-10", "3ª Gleba", null), ...both("3000-10", "Lapa", null)]),
    );
    expect(mixed("3").map(({ id }) => id)).toEqual(["3000-10", "1001-10"]);
  });

  it("finds nothing for an empty text or an unknown one", () => {
    expect(ids("")).toEqual([]);
    expect(ids(" - ")).toEqual([]);
    expect(ids("xyz")).toEqual([]);
  });
});
