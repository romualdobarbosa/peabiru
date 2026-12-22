import "./legend.css";
import { CORRIDOR_COLOR } from "../layers/corridors";
import { COLORS } from "../replay/color";
import { byId } from "./dom";

/** Gives the legend of `index.html` the same colors as the map. Returns the legend. */
export function startLegend(): HTMLElement {
  const legend = byId("legend", HTMLElement);
  for (const [name, [red, green, blue]] of Object.entries(COLORS)) {
    legend.style.setProperty(`--${name}`, `rgb(${red} ${green} ${blue})`);
  }
  legend.style.setProperty("--corridor", CORRIDOR_COLOR);
  return legend;
}
