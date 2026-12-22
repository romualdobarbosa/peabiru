import type { HourIndicators, Indicators } from "../replay/indicators";
import type { Segment } from "../replay/timeline";
import { type Chart, createChart } from "./chart";
import { hourSlots, type Slot, slotAt } from "./chart-data";
import { createElement } from "./dom";
import { formatMeasure, ofHour } from "./format";
import type { Tick } from "./run-time";

interface Series {
  /** Empty when the indicator has only one series. */
  name: string;
  valueOf(hour: HourIndicators): number | null;
}

interface Indicator {
  title: string;
  unit: string;
  series: Series[];
  note?: string;
}

const INDICATORS: Indicator[] = [
  {
    title: "Velocidade média na cidade",
    unit: "km/h",
    series: [{ name: "", valueOf: (hour) => hour.speed_kmh }],
  },
  {
    title: "Velocidade dentro e fora dos corredores",
    unit: "km/h",
    series: [
      { name: "Dentro", valueOf: (hour) => hour.corridor_speed_kmh },
      { name: "Fora", valueOf: (hour) => hour.outside_corridor_speed_kmh },
    ],
  },
  {
    title: "Espera média no ponto",
    unit: "min",
    series: [
      { name: "Na prática", valueOf: (hour) => minutes(hour.average_wait_secs) },
      { name: "Planejada", valueOf: (hour) => minutes(hour.scheduled_wait_secs) },
    ],
    note: "Calculada pelo intervalo entre os ônibus",
  },
];

export interface IndicatorsView {
  elements: HTMLElement[];
  /** Shows the hour that has a position of the run, from 0 to 1. */
  show(position: number): void;
  /** The hour on the screen in a sentence, for who hears it. */
  spoken(): string;
}

/** Creates the indicators that change with the hour. */
export function createIndicators(
  indicators: Indicators,
  segments: Segment[],
  end: number,
  ticks: Tick[],
): IndicatorsView {
  const heading = createElement("h2");
  const views = INDICATORS.map((indicator) => {
    const { title, unit, series, note } = indicator;
    const slots = hourSlots(segments, end, indicators, series.map(({ valueOf }) => valueOf));
    const names = series.map(({ name }) => name);
    const chart = createChart({ title, unit, names, slots, ticks });
    const values = names.map(() => createElement("strong"));
    return { indicator, slots, chart, values, element: createSection(title, names, values, chart, note) };
  });
  let shown = -1;

  return {
    elements: [heading, ...views.map(({ element }) => element)],
    show(position) {
      const index = slotAt(views[0]!.slots, position);
      if (index === shown) return;
      shown = index;
      heading.textContent = `Médias ${ofHour(segments[index]!.hour)}`;
      for (const { indicator, slots, chart, values } of views) {
        const slot: Slot = slots[index]!;
        chart.mark(slot);
        values.forEach((value, i) => {
          value.textContent = formatMeasure(slot.values[i]!, indicator.unit);
        });
      }
    },
    spoken() {
      const [speed, , wait] = views;
      const text = (view: typeof speed) =>
        `${view!.indicator.title}, ${view!.values[0]!.textContent}.`;
      return `${heading.textContent}. ${text(speed)} ${text(wait)}`;
    },
  };
}

function createSection(
  title: string,
  names: string[],
  values: HTMLElement[],
  chart: Chart,
  note?: string,
): HTMLElement {
  const section = createElement("section", "indicator");
  section.append(createElement("h3", "", title));
  const row = createElement("div", "values");
  names.forEach((name, i) => {
    const value = createElement("p");
    if (name) value.append(createElement("span", `key key-${i + 1}`, name), " ");
    value.append(values[i]!);
    row.append(value);
  });
  section.append(row);
  if (note) section.append(createElement("p", "note", note));
  section.append(chart.element);
  return section;
}

function minutes(seconds: number | null): number | null {
  return seconds === null ? null : seconds / 60;
}
