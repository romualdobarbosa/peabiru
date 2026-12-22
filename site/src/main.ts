import "maplibre-gl/dist/maplibre-gl.css";
import "./main.css";
import { createMap } from "./map";
import { byId } from "./panel/dom";
import { startDrawer } from "./panel/drawer";
import { ofHour } from "./panel/format";
import { paddingFor } from "./panel/free-space";
import { startLegend } from "./panel/legend";
import { startLineView } from "./panel/line-view";
import { loneTap } from "./panel/lone-tap";
import { startPanel } from "./panel/panel";
import { startSearch } from "./panel/search";
import { loadIndicators } from "./replay/indicators";
import { type Replay, startReplay } from "./replay/replay";
import type { Manifest } from "./replay/timeline";
import { startTooltip } from "./replay/tooltip";

/** The folder of the collection run in `public/data/`. */
const RUN_ID = "amostra-2026-12-18";
const DATA_URL = `${import.meta.env.BASE_URL}data/${RUN_ID}/`;
const ROUTES_URL = `${DATA_URL}routes.json`;

const legend = startLegend();
const drawer = startDrawer();
const notice = byId("notice", HTMLElement);

function hourNotice({ hour, state }: Replay["hour"]): string {
  if (state === "loading") return `Carregando os ônibus ${ofHour(hour)}`;
  if (state === "failed") return `Não deu pra baixar os ônibus ${ofHour(hour)}. Tentando de novo.`;
  return "";
}

async function main(): Promise<void> {
  const padding = () => paddingFor(drawer.box(), { width: innerWidth, height: innerHeight });
  const map = createMap("map", padding());
  // Only when the panel changes sides. To open or close it leaves the map where it is.
  drawer.onMove(() => map.setPadding(padding()));
  const styled = map.once("style.load");
  const indicators = loadIndicators(`${DATA_URL}indicators.json`);
  // The panel waits for it only later, and tells of its failure.
  indicators.catch(() => {});
  const response = await fetch(`${DATA_URL}manifest.json`);
  if (!response.ok) throw new Error(`manifest.json: HTTP ${response.status}`);
  const manifest = (await response.json()) as Manifest;
  await styled;
  const replay = startReplay(map, manifest, DATA_URL, indicators);
  startPanel(replay, manifest, indicators, drawer);
  // The search comes first, so that in each frame it writes in the panel before this measures it.
  startSearch(replay, ROUTES_URL, (routes) => showLine(routes));
  const showLine = startLineView(map, replay, { panelBox: () => drawer.restingBox(), legend });
  const emptyTap = loneTap(() => drawer.close());
  addEventListener("pointerdown", emptyTap.press, { capture: true });
  const updateTooltip = startTooltip(map, replay, ROUTES_URL, {
    panelBox: () => drawer.box(),
    legend,
    onEmptyClick: emptyTap.tap,
  });
  drawer.onResize(updateTooltip);
  replay.onFrame(() => {
    const text = hourNotice(replay.hour);
    if (notice.textContent !== text) notice.textContent = text;
  });
}

main().catch((error: unknown) => {
  console.error(error);
  notice.textContent = "Não deu pra carregar o replay. Tente recarregar a página.";
});
