import "./panel.css";
import type { Indicators } from "../replay/indicators";
import type { Replay } from "../replay/replay";
import type { Manifest } from "../replay/timeline";
import { BusCount, type CountText } from "./bus-count";
import { DayAxis } from "./day-axis";
import { byId, createElement, setText } from "./dom";
import type { Drawer } from "./drawer";
import { formatHour, NO_DATA } from "./format";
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
  drawer: Drawer,
): void {
  const { clock, end, buses } = replay;
  const busHedge = byId("bus-hedge", HTMLElement);
  const busValue = byId("bus-count", HTMLElement);
  const list = byId("indicators", HTMLElement);
  const hourStatus = byId("hour-status", HTMLElement);
  const runTime = new RunTime(manifest);
  const updateTimeBar = startTimeBar(clock, runTime, new DayAxis(manifest, end));
  const busCount = new BusCount();
  const isOpen = startSections();
  let view: IndicatorsView | null = null;
  let shownHour = clock.segment.hour;

  const update = (): void => {
    updateTimeBar();
    const { hedge, value } = busText();
    setText(busHedge, hedge);
    setText(busValue, value);
    const { hour } = clock.segment;
    view?.show(hour);
    if (hour === shownHour) return;
    shownHour = hour;
    const isSpoken = !clock.isPlaying || clock.speed <= SPOKEN_SPEED;
    setText(hourStatus, isSpoken ? hourText(hour) : "");
  };

  /** The new hour for who hears it, with only what the panel is showing. */
  const hourText = (hour: number): string => {
    if (!drawer.isOpen) return `${formatHour(hour)}.`;
    if (view && isOpen("statistics")) return view.spoken();
    if (!replay.trips) return `${formatHour(hour)}.`;
    const { hedge, value } = busText();
    return `${formatHour(hour)}. Ônibus em circulação agora, ${`${hedge} ${value}`.trim()}.`;
  };

  const busText = (): CountText => {
    if (replay.trips) return busCount.write(buses.count);
    return { hedge: "", value: replay.hour.state === "failed" ? NO_DATA : "carregando" };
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

  setText(byId("run-dates", HTMLElement), runTime.dates(end));
  update();
  replay.onFrame(update);
  byId("panel", HTMLElement).hidden = false;
}
