import "./chart.css";
import { scaleTop, type Slot, stepPath } from "./chart-data";
import { createElement } from "./dom";
import { formatHour, formatMeasure, NO_DATA } from "./format";

const SVG = "http://www.w3.org/2000/svg";
/** The hours to write under the charts and under the time bar. */
const TICK_HOURS = [0, 6, 12, 18, 23];
/** Two hours closer than this, from 0 to 1, would be written one over the other. */
const TICK_ROOM = 0.1;

export interface ChartOptions {
  title: string;
  unit: string;
  /** The name of each series. The second one is drawn dashed. */
  names: string[];
  slots: Slot[];
}

export interface Chart {
  element: HTMLElement;
  /** Marks the hour that is playing. The lines are not drawn again. */
  mark(slot: Slot): void;
}

/** Draws the hours of an indicator, in steps, as each value is of a whole hour. */
export function createChart({ title, unit, names, slots }: ChartOptions): Chart {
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
  // The first series goes over the second one.
  for (let series = names.length - 1; series >= 0; series--) {
    svg.append(createPath(`series-${series + 1}`, stepPath(slots, series, top)));
  }
  for (const slot of slots) svg.append(createHoverArea(slot, names, unit));
  plot.append(now, svg);

  const axis = createElement("div", "ticks");
  const labels = createTicks();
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
      TICK_HOURS.forEach((tick, i) => {
        labels[i]!.hidden = Math.abs(tick / 24 - from) < TICK_ROOM;
      });
    },
  };
}

/** The names of some hours, each one where it begins. */
export function createTicks(): HTMLElement[] {
  return TICK_HOURS.map((hour) => {
    const label = createElement("span", "", formatHour(hour));
    label.style.left = `${(100 * hour) / 24}%`;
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

/** The same values as the chart, in text. The hours without data are left out. */
function describe(slots: Slot[], names: string[], unit: string): string {
  return names
    .map((name, series) => {
      const hours = slots
        .filter(({ values }) => values[series] !== null)
        .map(({ hour, values }) => `${formatHour(hour)} ${formatMeasure(values[series]!, unit)}`);
      return `${name ? `${name}: ` : ""}${hours.join(", ") || NO_DATA}.`;
    })
    .join(" ");
}
