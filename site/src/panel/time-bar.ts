import type { ReplayClock } from "../replay/clock";
import { DAY_SECONDS } from "../replay/timeline";
import { createTicks } from "./chart";
import type { DayAxis } from "./day-axis";
import { byId, createElement, setText } from "./dom";
import { formatSpeed } from "./format";
import type { RunTime } from "./run-time";
import { seekByKey } from "./seek-keys";

/** Seconds of the day between two positions of the thumb. Less would not move it a pixel. */
const THUMB_STEP = 60;
/** Real time between two readings aloud, when the bar has the focus and time passes. */
const SPEAK_EVERY_MS = 5000;

/** Connects the time controls to the clock. Returns what to call at each frame. */
export function startTimeBar(
  clock: ReplayClock,
  runTime: RunTime,
  axis: DayAxis,
): () => void {
  const play = byId("play", HTMLButtonElement);
  const seek = byId("seek", HTMLInputElement);
  const clockText = byId("clock", HTMLElement);
  const dateText = byId("date", HTMLElement);
  const speeds = [...byId("speeds", HTMLElement).querySelectorAll("button")];
  const speedNote = byId("speed-note", HTMLElement);
  seek.max = String(DAY_SECONDS);
  byId("seek-ticks", HTMLElement).append(...createTicks());
  for (const { from, to } of axis.spans) {
    const span = createElement("span");
    span.style.left = `${100 * from}%`;
    span.style.width = `${100 * (to - from)}%`;
    byId("seek-data", HTMLElement).append(span);
  }

  /** While the thumb is held the clock stops, and goes on after it if it was going. */
  let isHeld = false;
  let playsAfter = false;
  let shownMinute = NaN;
  let spokenMinute = NaN;
  let spokenAtMs = 0;
  let shownState = "";

  const update = (): void => {
    const { time, speed } = clock;
    const isPlaying = clock.isPlaying || (isHeld && playsAfter);
    const state = `${isPlaying} ${speed}`;
    if (state !== shownState) {
      shownState = state;
      play.dataset.playing = String(isPlaying);
      play.ariaLabel = isPlaying ? "Pausar" : "Tocar";
      for (const button of speeds) {
        button.ariaPressed = String(Number(button.dataset.speed) === speed);
      }
      setText(speedNote, formatSpeed(speed));
    }

    const minute = runTime.minute(time);
    if (minute !== shownMinute) {
      shownMinute = minute;
      setText(clockText, runTime.clock(time));
      setText(dateText, `${runTime.date(time)}, horário de São Paulo`);
    }
    const isOften = isPlaying && !isHeld && document.activeElement === seek;
    if (minute !== spokenMinute && (!isOften || performance.now() - spokenAtMs > SPEAK_EVERY_MS)) {
      spokenMinute = minute;
      spokenAtMs = performance.now();
      seek.ariaValueText = runTime.spoken(time);
    }

    if (isHeld) return;
    const value = String(Math.floor(axis.secondOfDay(time) / THUMB_STEP) * THUMB_STEP);
    if (seek.value !== value) seek.value = value;
  };

  /** Goes to a second of the day, or to the closest one that the run has. */
  const goTo = (second: number): void => {
    clock.seek(axis.timeAt(second));
    spokenMinute = NaN;
    spokenAtMs = 0;
    update();
  };

  const release = (): void => {
    if (!isHeld) return;
    isHeld = false;
    if (playsAfter) clock.play();
    update();
  };

  play.addEventListener("click", () => {
    if (clock.isPlaying) clock.pause();
    else clock.play();
    update();
  });
  for (const button of speeds) {
    button.title = button.ariaLabel = formatSpeed(Number(button.dataset.speed));
    button.addEventListener("click", () => {
      clock.speed = Number(button.dataset.speed);
      update();
    });
  }
  seek.addEventListener("pointerdown", ({ button }) => {
    if (button !== 0 || isHeld) return;
    playsAfter = clock.isPlaying;
    isHeld = true;
    clock.pause();
  });
  seek.addEventListener("input", () => goTo(Number(seek.value)));
  // The pointer may be let go anywhere on the page, or outside it.
  for (const type of ["pointerup", "pointercancel", "blur"]) addEventListener(type, release);
  seek.addEventListener("keydown", (event) => {
    if (event.altKey || event.ctrlKey || event.metaKey) return;
    const target = seekByKey(event.key, axis.secondOfDay(clock.time));
    if (target === null) return;
    event.preventDefault();
    goTo(target);
  });

  return update;
}
