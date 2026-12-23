import "../main.css";
import "../text-page.css";
import "./statistics.css";
import { createChart } from "../panel/chart";
import { hourSlots } from "../panel/chart-data";
import { byId, createElement } from "../panel/dom";
import { formatCount, formatHour, formatMeasure } from "../panel/format";
import { createLineSearch, groupLines, type Line } from "../panel/line-search";
import { type Indicators, loadIndicators } from "../replay/indicators";
import { loadRoutes } from "../replay/routes";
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

/** The line and the minutes come in the address, so that a shared link opens on them. */
function startWait({ lines, daytime }: Statistics, names: Names): void {
  const input = byId("wait-line", HTMLInputElement);
  const slider = byId("wait-minutes", HTMLInputElement);
  const share = byId("wait-share", HTMLButtonElement);
  const byLine = new Map(lines.map((line) => [line.id, line]));
  const search = createLineSearch(
    lines.map(({ id }) => names.get(id) ?? { id, headsigns: [], routes: [] }),
  );
  const chart = createWaitChart(slider);
  byId("wait-chart", HTMLElement).append(chart.element);
  byId("wait-lines", HTMLDataListElement).append(
    ...lines.map(({ id }) => {
      const option = createElement("option", "", nameOf(names, id));
      option.value = id;
      return option;
    }),
  );
  fill(
    "wait-hours",
    `Vale pra quem chega no ponto sem olhar o horário, das ${daytime[0]}h às ${daytime[1]}h. Os pontos perto das pontas da linha ficam de fora.`,
  );

  const address = new URLSearchParams(location.search);
  let line: LineWait = byLine.get(address.get("linha") ?? "") ?? byLine.get(input.value) ?? lines[0]!;
  const asked = Number(address.get("espera") ?? slider.value);
  if (Number.isInteger(asked) && asked >= 0 && asked <= Number(slider.max)) {
    slider.value = String(asked);
  }

  const show = (): void => {
    const waited = Number(slider.value);
    const answer = text.answerText(line, waited);
    // Word joiners keep the number of the line in one piece.
    fill("wait-answer", answer.replace(line.id, line.id.replace("-", "\u2060-\u2060")));
    fill("wait-change", text.changeText(line, waited));
    fill("wait-name", nameOf(names, line.id));
    fill("wait-minutes-text", text.minutesText(60 * waited).replace("menos de 1 minuto", "acabei de chegar"));
    slider.setAttribute("aria-valuetext", `${waited} minutos. ${answer}`);
    fill("wait-status", "");
    chart.show(line, waited);
  };
  const remember = (): void => {
    history.replaceState(null, "", `?linha=${line.id}&espera=${slider.value}`);
  };
  const choose = (): void => {
    const found = byLine.get(input.value.trim()) ?? byLine.get(search(input.value)[0]?.id ?? "");
    if (found) line = found;
    input.value = line.id;
    show();
    if (!found) fill("wait-status", "Não achei essa linha.");
    remember();
  };

  input.value = line.id;
  show();
  slider.addEventListener("input", show);
  slider.addEventListener("change", remember);
  input.addEventListener("change", choose);
  // So that the list opens with every line, and not only the one that is there.
  input.addEventListener("focus", () => input.select());
  share.addEventListener("click", async () => {
    remember();
    const message = text.answerText(line, Number(slider.value));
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

  const change = text.cityChange(lines, CITY_WAITED);
  if (change) {
    fill(
      "wait-city",
      `Em ${formatCount(change.shorter)} das ${formatCount(change.lines)} linhas que deu pra medir, falta mesmo menos depois de ${CITY_WAITED} minutos no ponto. Só que, em metade das linhas, esses ${CITY_WAITED} minutos tiram no máximo ${formatMeasure(change.medianGain / 60, "min")} do que falta.`,
    );
  }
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
  const { faster, hours } = text.corridorHours(indicators.hours);
  fill(
    "corridor-text",
    `Em ${faster} das ${hours} horas medidas, o ônibus andou mais rápido dentro do corredor do que fora.`,
  );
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
  const roles = place.dataset.roles!.split("|");
  const lines = ids.map((id) => compared[id]!);

  const table = createElement("table");
  const head = createElement("tr");
  head.append(createElement("td"));
  ids.forEach((id, i) => {
    const cell = createElement("th");
    cell.scope = "col";
    cell.append(
      createElement("span", `key key-${i + 1}`, id),
      createElement("small", "", roles[i]!),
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
  fill("fact-laps", text.earthLaps(fleet.distance_km));
  fill("fact-laps-text", `voltas na Terra, com ${formatCount(fleet.distance_km)} km rodados`);
}

async function main(): Promise<void> {
  const [statistics, indicators, routes] = await Promise.all([
    loadStatistics(`${DATA_URL}statistics.json`),
    loadIndicators(`${DATA_URL}indicators.json`),
    loadRoutes(ROUTES_URL),
  ]);
  const names: Names = new Map(groupLines(routes).map((line) => [line.id, line]));
  startWait(statistics, names);
  showCity(statistics);
  showCorridors(indicators);
  for (const place of document.querySelectorAll<HTMLElement>(".duel")) {
    showDuel(place, statistics, names);
  }
  showFacts(statistics, indicators, names);
  byId("answers", HTMLElement).hidden = false;
  fill("page-status", "");
}

main().catch((error: unknown) => {
  console.error(error);
  fill("page-status", "Não deu pra carregar os números. Tente recarregar a página.");
});
