import "maplibre-gl/dist/maplibre-gl.css";
import "./main.css";
import { createMap } from "./map";
import { byId } from "./panel/dom";
import { ofHour } from "./panel/format";
import { startLegend } from "./panel/legend";
import { startPanel } from "./panel/panel";
import { loadIndicators } from "./replay/indicators";
import { type Replay, startReplay } from "./replay/replay";
import type { Manifest } from "./replay/timeline";
import { startTooltip } from "./replay/tooltip";

/** The folder of the collection run in `public/data/`. */
const RUN_ID = "amostra-2026-12-18";
const DATA_URL = `${import.meta.env.BASE_URL}data/${RUN_ID}/`;

const legend = startLegend();
const notice = byId("notice", HTMLElement);

function hourNotice({ hour, state }: Replay["hour"]): string {
  if (state === "loading") return `Carregando os ônibus ${ofHour(hour)}`;
  if (state === "failed") return `Não deu pra baixar os ônibus ${ofHour(hour)}. Tentando de novo.`;
  return "";
}

async function main(): Promise<void> {
  const map = createMap("map");
  const styled = map.once("style.load");
  const indicators = loadIndicators(`${DATA_URL}indicators.json`);
  // The panel waits for it only later, and tells of its failure.
  indicators.catch(() => {});
  const response = await fetch(`${DATA_URL}manifest.json`);
  if (!response.ok) throw new Error(`manifest.json: HTTP ${response.status}`);
  const manifest = (await response.json()) as Manifest;
  await styled;
  const replay = startReplay(map, manifest, DATA_URL, indicators);
  startPanel(replay, manifest, indicators);
  startTooltip(map, replay, `${DATA_URL}routes.json`, legend);
  replay.onFrame(() => {
    const text = hourNotice(replay.hour);
    if (notice.textContent !== text) notice.textContent = text;
  });
}

main().catch((error: unknown) => {
  console.error(error);
  notice.textContent = "Não deu pra carregar o replay. Tente recarregar a página.";
});
