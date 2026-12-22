import "./panel.css";
import type { Indicators } from "../replay/indicators";
import type { Replay } from "../replay/replay";
import type { Manifest } from "../replay/timeline";
import { DayAxis } from "./day-axis";
import { byId, createElement, setText } from "./dom";
import { formatCount, formatHour, NO_DATA } from "./format";
import { createIndicators, type IndicatorsView } from "./indicators";
import { RunTime } from "./run-time";
import { startSections } from "./sections";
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
  const busCount = byId("bus-count", HTMLElement);
  const list = byId("indicators", HTMLElement);
  const hourStatus = byId("hour-status", HTMLElement);
  const updateTimeBar = startTimeBar(clock, new RunTime(manifest), new DayAxis(manifest, end));
  const isOpen = startSections();
  let view: IndicatorsView | null = null;
  let shownHour = clock.segment.hour;

  const update = (): void => {
    updateTimeBar();
    setText(busCount, busText());
    const { hour } = clock.segment;
    view?.show(hour);
    if (hour === shownHour) return;
    shownHour = hour;
    const isSpoken = !clock.isPlaying || clock.speed <= SPOKEN_SPEED;
    setText(hourStatus, isSpoken ? hourText(hour) : "");
  };

  /** The new hour for who hears it, with only what the panel is showing. */
  const hourText = (hour: number): string => {
    if (view && isOpen("statistics")) return view.spoken();
    const count = replay.trips ? ` Ônibus em circulação agora, ${busText()}.` : "";
    return `${formatHour(hour)}.${count}`;
  };

  const busText = (): string => {
    if (replay.trips) return formatCount(buses.count);
    return replay.hour.state === "failed" ? NO_DATA : "carregando";
  };

  indicators.then(
    (loaded) => {
      view = createIndicators(loaded);
      view.show(clock.segment.hour);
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
