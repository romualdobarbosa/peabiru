import type { Route } from "../replay/routes";

/** A line, with its two directions together. */
export interface Line {
  /** The whole number, such as `1012-10`. */
  id: string;
  /** Where each direction goes to. A line that goes around has only one. */
  headsigns: string[];
  /** Positions of its directions in `routes.json`, as in `HourTrips.routes`. */
  routes: number[];
}

/** How the headsigns shorten words, and what people may write instead. */
const SHORT_WORDS: Record<string, string> = {
  baln: "balneario",
  cem: "cemiterio",
  chac: "chacara",
  cid: "cidade",
  conj: "conjunto",
  d: "dom",
  est: "estacao",
  hab: "habitacional",
  hosp: "hospital",
  jd: "jardim",
  lgo: "largo",
  pca: "praca",
  pq: "parque",
  princ: "princesa",
  res: "residencial",
  shop: "shopping",
  sta: "santa",
  sto: "santo",
  term: "terminal",
  vl: "vila",
};
const LONG_WORDS = Object.fromEntries(
  Object.entries(SHORT_WORDS).map(([short, long]) => [long, short]),
);

/** Returns the words of a text in lower case, without accents or punctuation. */
export function wordsOf(text: string): string[] {
  const plain = text.normalize("NFKD").replace(/\p{Mark}/gu, "").toLowerCase();
  return plain.match(/[a-z0-9]+/g) ?? [];
}

/** Puts the directions of each line together, in the order of `routes.json`. */
export function groupLines(routes: Route[]): Line[] {
  const lines = new Map<string, Line>();
  routes.forEach(({ route_id: id, headsign }, index) => {
    let line = lines.get(id);
    if (!line) lines.set(id, (line = { id, headsigns: [], routes: [] }));
    line.routes.push(index);
    if (headsign && !line.headsigns.includes(headsign)) line.headsigns.push(headsign);
  });
  return [...lines.values()];
}

/**
 * Prepares the search by number or destination.
 *
 * @returns Gives the lines for a text. First those whose number begins with it, and then
 * those that have all its words, or the beginning of them: a destination that begins with
 * the text, then one that has it anywhere, then the number and both destinations together.
 */
export function createLineSearch(lines: Line[]): (text: string) => Line[] {
  const entries = lines.map((line) => ({
    line,
    number: wordsOf(line.id).join(""),
    destinations: line.headsigns.map((headsign) =>
      wordsOf(headsign).map((word) => [word, SHORT_WORDS[word] ?? LONG_WORDS[word] ?? word]),
    ),
  }));

  return (text) => {
    const words = wordsOf(text);
    if (words.length === 0) return [];
    const number = words.join("");
    const isLike = (forms: string[] | undefined, word: string): boolean =>
      forms?.some((form) => form.startsWith(word)) ?? false;
    const hasAll = (names: string[][]): boolean =>
      words.every((word) => names.some((name) => isLike(name, word)));

    const ranked: Line[][] = [[], [], [], []];
    for (const { line, number: lineNumber, destinations } of entries) {
      if (lineNumber.startsWith(number)) ranked[0]!.push(line);
      else if (destinations.some((names) => words.every((word, i) => isLike(names[i], word)))) {
        ranked[1]!.push(line);
      } else if (destinations.some((names) => hasAll(names))) ranked[2]!.push(line);
      else if (hasAll([[lineNumber], ...destinations.flat()])) ranked[3]!.push(line);
    }
    return ranked.flat();
  };
}
