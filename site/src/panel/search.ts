import "./search.css";
import type { Replay } from "../replay/replay";
import { loadRoutes } from "../replay/routes";
import { byId, createElement, setText } from "./dom";
import { COMPACT } from "./drawer";
import { NO_DATA } from "./format";
import { createLineSearch, groupLines, type Line } from "./line-search";
import { steadyCount } from "./steady-count";

const MAX_RESULTS = 6;

/** Says how many buses of the chosen line are on the move. The number is the real one. */
export function lineCountText(count: number): string {
  return `${count || "Nenhum"} ônibus da linha rodando agora`;
}

/** Says what the map is showing, where there is no room for the search. */
export function lineNoteText(id: string, count: number): string {
  return `Linha ${id} em destaque, ${count || "nenhum"} ônibus`;
}

/** Says how many lines were found, for who hears it. */
export function foundText(found: number): string {
  if (found === 0) return "Nenhuma linha encontrada";
  return found === 1 ? "1 linha encontrada" : `${found} linhas encontradas`;
}

/**
 * Connects the search of the panel. The line that is chosen stands out on the map until
 * another one is, or until the field is cleared.
 *
 * @param onChoose Gets the routes of each line that is chosen, or null when it is cleared.
 */
export function startSearch(
  replay: Replay,
  routesUrl: string,
  onChoose: (routes: readonly number[] | null) => void,
): void {
  const panel = byId("panel", HTMLElement);
  const box = byId("search", HTMLElement);
  const input = byId("search-input", HTMLInputElement);
  const clearButton = byId("search-clear", HTMLButtonElement);
  const list = byId("search-results", HTMLElement);
  const note = byId("search-note", HTMLElement);
  const lineCount = byId("line-count", HTMLElement);
  const lineNote = byId("line-note", HTMLElement);
  const status = byId("search-status", HTMLElement);
  const compact = matchMedia(COMPACT);

  let search: Promise<(text: string) => Line[]> | null = null;
  let shown: Line[] = [];
  /** The option that the arrows are at, or -1. */
  let active = -1;
  let chosen: Line | null = null;
  /** The choice waits for the next frame to be spoken, with its number of buses. */
  let isNews = false;
  /** Each new text leaves behind the search of the one before it. */
  let turn = 0;

  const loadSearch = () => {
    search ??= loadRoutes(routesUrl).then((routes) => createLineSearch(groupLines(routes)));
    // The next text tries again.
    search.catch(() => (search = null));
    return search;
  };

  const say = (text: string): void => {
    note.hidden = text === "";
    setText(note, text);
  };

  const activate = (index: number): void => {
    list.children[active]?.setAttribute("aria-selected", "false");
    active = index;
    const option = list.children[index];
    option?.setAttribute("aria-selected", "true");
    option?.scrollIntoView({ block: "nearest" });
    if (option) input.setAttribute("aria-activedescendant", option.id);
    else input.removeAttribute("aria-activedescendant");
  };

  const show = (lines: Line[]): void => {
    activate(-1);
    shown = lines;
    list.replaceChildren(...lines.map(optionOf));
    list.scrollTop = 0;
    list.hidden = lines.length === 0;
    input.ariaExpanded = String(!list.hidden);
  };

  const close = (): void => {
    turn++;
    show([]);
    say("");
  };

  const refresh = async (): Promise<void> => {
    const text = input.value;
    clearButton.hidden = text === "";
    close();
    const mine = turn;
    if (text.trim() === "") return setText(status, "");
    try {
      if (!search) say("Carregando as linhas");
      const found = (await loadSearch())(text);
      if (mine !== turn) return;
      show(found.slice(0, MAX_RESULTS));
      const more = found.length - shown.length;
      if (found.length === 0) say("Nenhuma linha com esse número ou destino");
      else say(more > 0 ? `Tem mais ${more}. Escreva mais um pouco pra achar.` : "");
      setText(status, foundText(found.length));
    } catch (error) {
      console.warn("Peabiru:", error);
      if (mine === turn) say("Não deu pra carregar as linhas. Tente de novo.");
    }
  };

  const choose = (line: Line | null): void => {
    close();
    chosen = line;
    isNews = line !== null;
    count.reset();
    input.value = line ? textOf(line) : "";
    clearButton.hidden = line === null;
    lineCount.hidden = line === null;
    panel.classList.toggle("filtered", line !== null);
    const routes = line?.routes ?? null;
    replay.highlight(routes);
    onChoose(routes);
  };

  const clear = (): void => {
    const hadLine = chosen !== null;
    choose(null);
    setText(status, hadLine ? "Todas as linhas de volta no mapa" : "");
  };

  /** Puts the keyboard of the phone away, to leave the map in sight. */
  const pick = (line: Line): void => {
    choose(line);
    if (compact.matches) input.blur();
  };

  const isChosenText = (): boolean => chosen !== null && input.value === textOf(chosen);

  input.addEventListener("input", () => {
    if (input.value === "" && chosen) clear();
    else void refresh();
  });
  input.addEventListener("focus", () => {
    panel.classList.add("searching");
    followView();
    if (!isChosenText()) void refresh();
  });
  // What is written over a chosen line is another search.
  input.addEventListener("click", () => {
    if (isChosenText()) input.select();
  });
  input.addEventListener("blur", () => {
    panel.classList.remove("searching");
    close();
    if (chosen) input.value = textOf(chosen);
  });
  input.addEventListener("keydown", (event) => {
    if (event.isComposing || event.altKey || event.ctrlKey || event.metaKey) return;
    const { key } = event;
    if (key === "Escape") {
      // Here it is not for the tooltip.
      event.stopPropagation();
      event.preventDefault();
      if (list.hidden && note.hidden) return clear();
      close();
    } else if (key === "Enter") {
      const line = shown[Math.max(active, 0)];
      if (line) pick(line);
    } else if (key === "ArrowDown" || key === "ArrowUp") {
      event.preventDefault();
      if (list.hidden) {
        if (!isChosenText()) void refresh();
        return;
      }
      const step = key === "ArrowDown" ? 1 : -1;
      // From the field to the first or to the last, and around.
      const places = shown.length + 1;
      activate(((active + 1 + step + places) % places) - 1);
    }
  });

  // A press outside the field would take the focus from it, and close the list.
  box.addEventListener("mousedown", (event) => {
    if (event.target !== input) event.preventDefault();
  });
  list.addEventListener("click", ({ target }) => {
    const option = (target as Element).closest("li");
    const line = option && shown[[...list.children].indexOf(option)];
    if (line) pick(line);
  });
  clearButton.addEventListener("click", () => {
    // By the keyboard, the button that goes away has the focus.
    if (document.activeElement === clearButton) input.focus();
    clear();
  });

  // The keyboard of a phone covers the page without changing its size.
  const view = window.visualViewport;
  const followView = (): void => {
    if (!view || !panel.classList.contains("searching")) return;
    panel.style.setProperty("--view-top", `${view.offsetTop}px`);
    panel.style.setProperty("--view-height", `${view.height}px`);
  };
  view?.addEventListener("resize", followView);
  view?.addEventListener("scroll", followView);

  const count = steadyCount((buses) => {
    setText(lineCount, lineCountText(buses));
    setText(lineNote, lineNoteText(chosen!.id, buses));
  });
  replay.onFrame(() => {
    if (!chosen) return;
    const { lit, trips, hour } = replay;
    if (!lit || !trips) {
      count.reset();
      const text = hour.state === "failed" ? `Ônibus da linha, ${NO_DATA}` : "Carregando os ônibus";
      setText(lineCount, text);
      setText(lineNote, `Linha ${chosen.id} em destaque`);
      return;
    }
    count.write(lit.count);
    if (!isNews) return;
    isNews = false;
    setText(status, lineNoteText(chosen.id, lit.count));
  });
}

function textOf({ id, headsigns }: Line): string {
  return [id, headsigns.join(" / ")].filter(Boolean).join(" · ");
}

function optionOf({ id, headsigns }: Line, index: number): HTMLElement {
  const option = createElement("li");
  option.id = `search-result-${index}`;
  option.role = "option";
  option.ariaSelected = "false";
  const names = createElement("div");
  names.append(...headsigns.map((headsign) => createElement("span", "", headsign)));
  // The spaces are for who hears it, or else the texts would come as one word.
  option.append(createElement("b", "", id), " ", names);
  return option;
}
