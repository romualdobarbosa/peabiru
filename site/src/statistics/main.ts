import "../main.css";
import "../text-page.css";
import "./statistics.css";
import { createChart } from "../panel/chart";
import { hourSlots } from "../panel/chart-data";
import { byId, createElement } from "../panel/dom";
import { formatCount, formatHour, formatMeasure } from "../panel/format";
import { createLineSearch, groupLines, type Line } from "../panel/line-search";
import { RunTime } from "../panel/run-time";
import { type Indicators, loadIndicators } from "../replay/indicators";
import { loadRoutes } from "../replay/routes";
import type { Manifest } from "../replay/timeline";
import { DATA_URL, ROUTES_URL } from "../run";
import { type ComparedLine, type LineWait, loadStatistics, type Statistics } from "./data";
import * as text from "./text";
import { createWaitChart } from "./wait-chart";

/** The wait that the text about the whole city uses. */
const CITY_WAITED = 10;

type Names = Map<string, Line>;

function nameOf(names: Names, id: string): string {
  return names.get(id)?.headsigns.join(" / ") ?? "";
}

function fill(id: string, content: string): void {
  byId(id, HTMLElement).textContent = content;
}

/** What the visitor chose comes in the address, so that a shared link opens on it. */
function startWait({ periods }: Statistics, names: Names): void {
  const input = byId("wait-line", HTMLInputElement);
  const slider = byId("wait-minutes", HTMLInputElement);
  const night = byId("wait-night", HTMLInputElement);
  const day = byId("wait-day", HTMLInputElement);
  const ids = [
    ...new Set([...periods.day.lines, ...periods.night.lines].map(({ id }) => id)),
  ].sort();
  const byPeriod = {
    day: new Map(periods.day.lines.map((line) => [line.id, line])),
    night: new Map(periods.night.lines.map((line) => [line.id, line])),
  };
  const search = createLineSearch(
    ids.map((id) => names.get(id) ?? { id, headsigns: [], routes: [] }),
  );
  const chart = createWaitChart(slider);
  byId("wait-chart", HTMLElement).append(chart.element);
  byId("wait-lines", HTMLDataListElement).append(
    ...ids.map((id) => {
      const option = createElement("option", "", nameOf(names, id));
      option.value = id;
      return option;
    }),
  );

  const address = new URLSearchParams(location.search);
  const askedLine = address.get("linha") ?? "";
  let id = ids.includes(askedLine) ? askedLine : input.value;
  const asked = Number(address.get("espera") ?? slider.value);
  if (Number.isInteger(asked) && asked >= 0 && asked <= Number(slider.max)) {
    slider.value = String(asked);
  }
  // Set in both cases, as the browser may bring back the choice of the last visit.
  night.checked = address.get("periodo") === "madrugada";
  day.checked = !night.checked;

  const answer = (): string => {
    const line: LineWait | undefined = byPeriod[night.checked ? "night" : "day"].get(id);
    return line
      ? text.answerText(line, Number(slider.value))
      : text.missingText(id, night.checked);
  };
  const show = (): void => {
    const waited = Number(slider.value);
    const line = byPeriod[night.checked ? "night" : "day"].get(id);
    // Word joiners keep the number of the line in one piece.
    fill("wait-answer", answer().replace(id, id.replace("-", "\u2060-\u2060")));
    fill("wait-change", line ? text.changeText(line, waited) : "");
    fill("wait-name", nameOf(names, id));
    fill("wait-minutes-text", waited === 0 ? "acabei de chegar" : text.minutesText(60 * waited));
    slider.setAttribute("aria-valuetext", `${waited} minutos. ${answer()}`);
    fill("wait-status", "");
    chart.show(line ?? null, waited);
  };
  const showPeriod = (): void => {
    const { hours, lines } = periods[night.checked ? "night" : "day"];
    fill(
      "wait-hours",
      `Vale pra quem chega no ponto sem olhar o horário, ${hours[0] < 2 ? "da" : "das"} ${hours[0]}h às ${hours[1]}h. Quem espera muito costuma estar numa hora de pouco ônibus, e isso também entra na média. Os pontos perto das pontas da linha ficam de fora.`,
    );
    fill("wait-city", text.cityText(text.cityChange(lines, CITY_WAITED), CITY_WAITED));
    show();
  };
  const remember = (): void => {
    const period = night.checked ? "&periodo=madrugada" : "";
    history.replaceState(null, "", `?linha=${id}&espera=${slider.value}${period}`);
  };
  const choose = (): void => {
    const typed = input.value.trim();
    const found = ids.includes(typed) ? typed : search(typed)[0]?.id;
    if (found) id = found;
    input.value = id;
    show();
    if (!found) fill("wait-status", "Não achei essa linha.");
    remember();
  };

  input.value = id;
  showPeriod();
  slider.addEventListener("input", show);
  slider.addEventListener("change", remember);
  for (const radio of [day, night]) {
    radio.addEventListener("change", () => {
      showPeriod();
      remember();
    });
  }
  input.addEventListener("change", choose);
  // So that writing takes the place of the line that is there.
  input.addEventListener("focus", () => input.select());
  byId("wait-share", HTMLButtonElement).addEventListener("click", async () => {
    remember();
    const message = answer();
    try {
      if (navigator.share) await navigator.share({ text: message, url: location.href });
      else {
        await navigator.clipboard.writeText(`${message} ${location.href}`);
        fill("wait-status", "Copiado. Agora é só colar.");
      }
    } catch (error) {
      if (error instanceof DOMException && error.name === "AbortError") return;
      fill("wait-status", "Não deu pra copiar. O endereço da página já leva pra essa resposta.");
    }
  });
}

function showCity({ city }: Statistics): void {
  const values = { even: city.even_secs, average: city.average_secs };
  const longest = Math.max(...Object.values(values).map((secs) => secs ?? 0), 1);
  for (const [name, secs] of Object.entries(values)) {
    fill(`city-${name}`, formatMeasure(secs === null ? null : secs / 60, "min"));
    byId(`city-${name}-bar`, HTMLElement).style.width = `${(100 * (secs ?? 0)) / longest}%`;
  }
  fill("city-bunched", text.percentText(city.bunched_share));
  fill("city-gaps", text.percentText(city.gap_share));
}

function showCorridors(indicators: Indicators): void {
  const slots = hourSlots(indicators, [
    (hour) => hour.corridor_speed_kmh,
    (hour) => hour.outside_corridor_speed_kmh,
  ]);
  const chart = createChart({
    title: "Velocidade dentro e fora dos corredores",
    unit: "km/h",
    names: ["Dentro", "Fora"],
    slots,
  });
  byId("corridor-chart", HTMLElement).append(chart.element);
  fill("corridor-text", text.corridorText(text.corridorHours(indicators.hours)));
}

const MEASURES: { name: string; valueOf(line: ComparedLine): string }[] = [
  { name: "Velocidade média", valueOf: (line) => formatMeasure(line.speed_kmh, "km/h") },
  {
    name: "Espera média",
    valueOf: ({ average_secs: secs }) => formatMeasure(secs === null ? null : secs / 60, "min"),
  },
  { name: "Ônibus colados", valueOf: (line) => text.percentText(line.bunched_share) },
];

/** Fills a place that has the two lines in `data-lines` and what each one is in `data-roles`. */
function showDuel(place: HTMLElement, { compared }: Statistics, names: Names): void {
  const ids = place.dataset.lines!.split(" ");
  const roles = (place.dataset.roles ?? "").split("|");
  const lines = ids.map((id) => compared[id]!);

  const table = createElement("table");
  const head = createElement("tr");
  head.append(createElement("td"));
  ids.forEach((id, i) => {
    const cell = createElement("th");
    cell.scope = "col";
    cell.append(
      createElement("span", `key key-${i + 1}`, id),
      createElement("small", "", roles[i] ?? ""),
      createElement("small", "", nameOf(names, id)),
    );
    head.append(cell);
  });
  table.append(head);
  for (const { name, valueOf } of MEASURES) {
    const row = createElement("tr");
    const label = createElement("th", "", name);
    label.scope = "row";
    row.append(label, ...lines.map((line) => createElement("td", "", valueOf(line))));
    table.append(row);
  }

  const chart = createChart({
    title: `Velocidade da ${ids.join(" e da ")}`,
    unit: "km/h",
    names: ids,
    slots: Array.from({ length: 24 }, (_, hour) => ({
      hour,
      from: hour / 24,
      to: (hour + 1) / 24,
      values: lines.map((line) => line.hourly_speed_kmh[hour] ?? null),
    })),
  });
  place.append(table, createElement("p", "note", "Velocidade em cada hora do dia"), chart.element);
}

function showFacts({ fleet }: Statistics, { hours }: Indicators, names: Names): void {
  const slowest = text.slowestHour(hours);
  fill("fact-hour", slowest ? formatHour(slowest.hour) : "sem dado");
  fill("fact-hour-text", formatMeasure(slowest?.speed_kmh ?? null, "km/h"));
  for (const end of ["slowest", "fastest"] as const) {
    const line = fleet[end];
    fill(`fact-${end}`, line?.id ?? "sem dado");
    if (line) {
      const speed = formatMeasure(line.speed_kmh, "km/h");
      fill(`fact-${end}-text`, [speed, nameOf(names, line.id)].filter(Boolean).join(", "));
    }
  }
  for (const end of ["most", "fewest"] as const) {
    fill(`fact-${end}`, formatHour(Number(fleet[end].time.split(":")[0])));
    fill(`fact-${end}-text`, text.busesText(fleet[end]));
  }
  fill("fact-laps", text.earthLaps(fleet.distance_km));
  fill("fact-laps-text", `voltas na Terra, com ${formatCount(fleet.distance_km)} km rodados`);
}

type RunManifest = Manifest & { window: { end: string } };

async function loadManifest(): Promise<RunManifest> {
  const response = await fetch(`${DATA_URL}manifest.json`);
  if (!response.ok) throw new Error(`manifest.json: HTTP ${response.status}`);
  return (await response.json()) as RunManifest;
}

async function main(): Promise<void> {
  const [statistics, indicators, routes, manifest] = await Promise.all([
    loadStatistics(`${DATA_URL}statistics.json`),
    loadIndicators(`${DATA_URL}indicators.json`),
    loadRoutes(ROUTES_URL),
    loadManifest(),
  ]);
  const names: Names = new Map(groupLines(routes).map((line) => [line.id, line]));
  startWait(statistics, names);
  showCity(statistics);
  showCorridors(indicators);
  for (const place of document.querySelectorAll<HTMLElement>(".duel")) {
    showDuel(place, statistics, names);
  }
  showFacts(statistics, indicators, names);
  const seconds = (Date.parse(manifest.window.end) - Date.parse(manifest.time_origin)) / 1000;
  fill("page-dates", `Os ônibus foram gravados ${new RunTime(manifest).dates(seconds)}.`);
  byId("answers", HTMLElement).hidden = false;
  fill("page-status", "");
}

main().catch((error: unknown) => {
  console.error(error);
  fill("page-status", "Não deu pra carregar os números. Tente recarregar a página.");
});
