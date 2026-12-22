import "maplibre-gl/dist/maplibre-gl.css";
import "./main.css";
import { createMap } from "./map";
import { type Replay, startReplay } from "./replay/replay";
import type { Manifest } from "./replay/timeline";

/** The folder of the collection run in `public/data/`. */
const RUN_ID = "amostra-2026-12-18";
const DATA_URL = `${import.meta.env.BASE_URL}data/${RUN_ID}/`;

const notice = document.createElement("p");
notice.id = "notice";
notice.role = "status";
document.body.append(notice);

function hourNotice({ hour, state }: Replay["hour"]): string {
  const ofHour = `${hour < 2 ? "da" : "das"} ${hour}h`;
  if (state === "loading") return `Carregando os ônibus ${ofHour}`;
  if (state === "failed") return `Não deu pra baixar os ônibus ${ofHour}. Tentando de novo.`;
  return "";
}

async function main(): Promise<void> {
  const map = createMap("map");
  const styled = map.once("style.load");
  const response = await fetch(`${DATA_URL}manifest.json`);
  if (!response.ok) throw new Error(`manifest.json: HTTP ${response.status}`);
  const manifest = (await response.json()) as Manifest;
  await styled;
  const replay = startReplay(map, manifest, DATA_URL);
  replay.onFrame(() => {
    const text = hourNotice(replay.hour);
    if (notice.textContent !== text) notice.textContent = text;
  });
}

main().catch((error: unknown) => {
  console.error(error);
  notice.textContent = "Não deu pra carregar o replay. Tente recarregar a página.";
});
