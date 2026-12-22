import "./panel.css";
import type { Indicators } from "../replay/indicators";
import type { Replay } from "../replay/replay";
import { type Manifest, readTimeline } from "../replay/timeline";
import { byId, createElement, setText } from "./dom";
import { formatCount, NO_DATA } from "./format";
import { createIndicators, type IndicatorsView } from "./indicators";
import { RunTime } from "./run-time";
import { startTimeBar } from "./time-bar";

/** Up to this speed an hour lasts a minute, enough to hear about each one. */
const SPOKEN_SPEED = 60;

/** Shows the panel, and keeps it at the time of the replay. */
export function startPanel(
  replay: Replay,
  manifest: Manifest,
  indicators: Promise<Indicators>,
): void {
  const { clock, end, buses } = replay;
  const { segments } = readTimeline(manifest);
  const runTime = new RunTime(manifest);
  const ticks = runTime.ticks(end);
  const busCount = byId("bus-count", HTMLElement);
  const list = byId("indicators", HTMLElement);
  const hourStatus = byId("hour-status", HTMLElement);
  const updateTimeBar = startTimeBar(replay, runTime, ticks);
  let view: IndicatorsView | null = null;
  let hourStart = clock.segment.start;

  const update = (): void => {
    updateTimeBar();
    setText(busCount, busText());
    view?.show(clock.time / end);
    const { start } = clock.segment;
    if (start === hourStart) return;
    hourStart = start;
    const isSpoken = view && (!clock.isPlaying || clock.speed <= SPOKEN_SPEED);
    setText(hourStatus, isSpoken ? view!.spoken() : "");
  };

  const busText = (): string => {
    if (replay.trips) return formatCount(buses.count);
    return replay.hour.state === "failed" ? NO_DATA : "carregando";
  };

  indicators.then(
    (loaded) => {
      view = createIndicators(loaded, segments, end, ticks);
      view.show(clock.time / end);
      list.replaceChildren(...view.elements);
    },
    (error: unknown) => {
      console.error(error);
      const text = "Não deu pra carregar os indicadores. Tente recarregar a página.";
      list.replaceChildren(createElement("p", "", text));
    },
  );

  update();
  replay.onFrame(update);
  byId("panel", HTMLElement).hidden = false;
}
