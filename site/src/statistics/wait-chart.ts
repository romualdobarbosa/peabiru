import { createElement } from "../panel/dom";
import type { LineWait } from "./data";

const SVG = "http://www.w3.org/2000/svg";
const SCALE_STEP = 5;

export interface WaitChart {
  element: HTMLElement;
  /** Without a line only the slider stays. */
  show(line: LineWait | null, waited: number): void;
}

/** Returns what would be left, in minutes, if the same buses came evenly spaced. */
export function evenLeft(line: LineWait, waited: number): number {
  return Math.max(0, line.even_secs / 60 - waited / 2);
}

/** Returns the path of the values that are not null, in a box of 100 by 100. */
export function linePath(values: (number | null)[], top: number): string {
  let path = "";
  let isDrawing = false;
  values.forEach((value, i) => {
    if (value !== null) {
      const x = (100 * i) / (values.length - 1);
      const y = 100 - (100 * value) / top;
      path += `${isDrawing ? "L" : "M"}${x.toFixed(2)} ${y.toFixed(2)}`;
    }
    isDrawing = value !== null;
  });
  return path;
}

/**
 * Draws how much is left for each minute already waited. The slider under it, which has the
 * same width, chooses the minute, so the dot answers to the mouse, the finger and the keyboard.
 */
export function createWaitChart(slider: HTMLInputElement): WaitChart {
  const element = createElement("div", "wait-chart");
  const scale = createElement("span", "chart-scale");
  const plot = createElement("div", "chart-plot");
  plot.ariaHidden = "true";
  const svg = document.createElementNS(SVG, "svg");
  svg.setAttribute("viewBox", "0 0 100 100");
  svg.setAttribute("preserveAspectRatio", "none");
  const even = document.createElementNS(SVG, "path");
  even.setAttribute("class", "series-2");
  const measured = document.createElementNS(SVG, "path");
  measured.setAttribute("class", "series-1");
  svg.append(even, measured);
  const stem = createElement("span", "wait-stem");
  const dot = createElement("span", "wait-dot");
  plot.append(svg, stem, dot);
  const axis = createElement("div", "ticks");
  axis.ariaHidden = "true";
  const last = Number(slider.max);
  for (let minute = 0; minute <= last; minute += 10) {
    const label = createElement("span", "", `${minute}`);
    label.style.left = `${(100 * minute) / last}%`;
    axis.append(label);
  }
  element.append(scale, plot, slider, axis);

  const minuteAt = (event: PointerEvent): number => {
    const box = plot.getBoundingClientRect();
    const share = (event.clientX - box.left) / box.width;
    return Math.round(Math.min(1, Math.max(0, share)) * last);
  };
  plot.addEventListener("click", (event) => {
    slider.value = String(minuteAt(event as PointerEvent));
    slider.dispatchEvent(new Event("input", { bubbles: true }));
    slider.dispatchEvent(new Event("change", { bubbles: true }));
  });

  return {
    element,
    show(line, waited) {
      plot.classList.toggle("empty", line === null);
      if (!line) {
        scale.textContent = "sem dado";
        return;
      }
      const values = line.remaining_secs.map((secs) => (secs === null ? null : secs / 60));
      const highest = Math.max(line.even_secs / 60, ...values.map((value) => value ?? 0));
      const top = Math.max(1, Math.ceil(highest / SCALE_STEP)) * SCALE_STEP;
      scale.textContent = `${top} min pela frente`;
      measured.setAttribute("d", linePath(values, top));
      even.setAttribute("d", linePath(values.map((_, i) => evenLeft(line, i)), top));
      const value = values[waited] ?? null;
      const x = `${(100 * waited) / last}%`;
      stem.style.left = x;
      dot.hidden = value === null;
      dot.style.left = x;
      dot.style.top = `${100 - (100 * (value ?? 0)) / top}%`;
    },
  };
}
