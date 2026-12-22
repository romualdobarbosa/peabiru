import { scaleTop, type Slot, stepPath } from "./chart-data";
import { createElement } from "./dom";
import { formatHour, formatMeasure } from "./format";
import type { Tick } from "./run-time";

const SVG = "http://www.w3.org/2000/svg";
/** Two hours closer than this, from 0 to 1, would be written one over the other. */
const TICK_ROOM = 0.1;

export interface ChartOptions {
  title: string;
  unit: string;
  /** The name of each series. The second one is drawn dashed. */
  names: string[];
  slots: Slot[];
  ticks: Tick[];
}

export interface Chart {
  element: HTMLElement;
  /** Marks the hour that is playing. The lines are not drawn again. */
  mark(slot: Slot): void;
}

/** Draws the hours of an indicator, in steps, as each value is of a whole hour. */
export function createChart({ title, unit, names, slots, ticks }: ChartOptions): Chart {
  const top = scaleTop(slots);
  const element = createElement("div", "chart");
  element.role = "img";
  element.ariaLabel = `${title}, hora a hora. ${describe(slots, names, unit)}`;

  const scale = createElement("span", "chart-scale", `${top} ${unit}`);
  const plot = createElement("div", "chart-plot");
  const now = createElement("div", "chart-now");
  const svg = document.createElementNS(SVG, "svg");
  svg.setAttribute("viewBox", "0 0 100 100");
  svg.setAttribute("preserveAspectRatio", "none");
  for (const { from, to, values } of slots) {
    if (values.every((value) => value === null)) {
      svg.append(createPath("chart-no-data", `M${100 * from} 100H${100 * to}`));
    }
  }
  // The first series goes over the second one.
  for (let series = names.length - 1; series >= 0; series--) {
    svg.append(createPath(`series-${series + 1}`, stepPath(slots, series, top)));
  }
  for (const slot of slots) svg.append(createHoverArea(slot, names, unit));
  plot.append(now, svg);

  const axis = createElement("div", "ticks");
  const labels = createTicks(ticks);
  const nowLabel = createElement("span", "tick-now");
  axis.append(...labels, nowLabel);
  element.append(scale, plot, axis);

  return {
    element,
    mark({ hour, from, to }) {
      now.style.left = `${100 * from}%`;
      now.style.width = `${100 * (to - from)}%`;
      nowLabel.style.left = `${100 * from}%`;
      nowLabel.textContent = formatHour(hour);
      ticks.forEach(({ position }, i) => {
        labels[i]!.hidden = Math.abs(position - from) < TICK_ROOM;
      });
    },
  };
}

/** The hours to write under a chart or under the time bar. */
export function createTicks(ticks: Tick[]): HTMLElement[] {
  return ticks.map(({ hour, position }) => {
    const label = createElement("span", "", formatHour(hour));
    label.style.left = `${100 * position}%`;
    return label;
  });
}

function createPath(className: string, d: string): SVGPathElement {
  const path = document.createElementNS(SVG, "path");
  path.setAttribute("class", className);
  path.setAttribute("d", d);
  return path;
}

/** An invisible area that tells the values of an hour to the mouse. */
function createHoverArea({ hour, from, to, values }: Slot, names: string[], unit: string) {
  const area = document.createElementNS(SVG, "rect");
  area.setAttribute("class", "chart-hover");
  area.setAttribute("x", `${100 * from}`);
  area.setAttribute("width", `${100 * (to - from)}`);
  area.setAttribute("height", "100");
  const title = document.createElementNS(SVG, "title");
  const lines = values.map((value, i) => [names[i], formatMeasure(value, unit)]);
  title.textContent = [formatHour(hour), ...lines.map((line) => line.filter(Boolean).join(" "))]
    .join("\n");
  area.append(title);
  return area;
}

/** The same values as the chart, in text. */
function describe(slots: Slot[], names: string[], unit: string): string {
  return names
    .map((name, series) => {
      const hours = slots.map(
        ({ hour, values }) => `${formatHour(hour)} ${formatMeasure(values[series] ?? null, unit)}`,
      );
      return `${name ? `${name}: ` : ""}${hours.join(", ")}.`;
    })
    .join(" ");
}
