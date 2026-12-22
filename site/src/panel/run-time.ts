import type { Manifest } from "../replay/timeline";

const MINUTE = 60;
const HOUR = 3600;
/** Hours between two marks of the time bar. The first that gives few marks is used. */
const TICK_HOURS = [1, 3, 6, 12];
const MAX_TICKS = 6;

/** An hour of the day on the time bar, with its position from 0 to 1. */
export interface Tick {
  hour: number;
  position: number;
}

/** Writes the seconds of the run as dates and times of São Paulo, not of the browser. */
export class RunTime {
  /** Second zero of the run, in seconds of Unix time. */
  readonly #origin: number;
  readonly #time: Intl.DateTimeFormat;
  readonly #weekday: Intl.DateTimeFormat;
  readonly #date: Intl.DateTimeFormat;

  constructor({ time_origin, time_zone: timeZone }: Pick<Manifest, "time_origin" | "time_zone">) {
    this.#origin = Date.parse(time_origin) / 1000;
    this.#time = new Intl.DateTimeFormat("pt-BR", {
      timeZone,
      hourCycle: "h23",
      hour: "2-digit",
      minute: "2-digit",
    });
    this.#weekday = new Intl.DateTimeFormat("pt-BR", { timeZone, weekday: "short" });
    this.#date = new Intl.DateTimeFormat("pt-BR", {
      timeZone,
      day: "2-digit",
      month: "2-digit",
      year: "numeric",
    });
  }

  /** A number that changes when, and only when, the texts may change. */
  minute(time: number): number {
    return Math.floor((this.#origin + time) / MINUTE);
  }

  /** The time as in "14:32". */
  clock(time: number): string {
    return this.#time.format(this.#moment(time));
  }

  /** The time as in "14h32", for who hears it. */
  spoken(time: number): string {
    const [hour, minute] = this.clock(time).split(":");
    return `${Number(hour)}h${minute === "00" ? "" : minute}`;
  }

  /** The date as in "sex, 18/12/2026". */
  date(time: number): string {
    const moment = this.#moment(time);
    const weekday = this.#weekday.format(moment).replace(".", "");
    return `${weekday}, ${this.#date.format(moment)}`;
  }

  /** The hours to write under a run that ends at a second. */
  ticks(end: number): Tick[] {
    const hours: Tick[] = [];
    const first = Math.ceil(this.#origin / HOUR) * HOUR - this.#origin;
    for (let time = first; time < end; time += HOUR) {
      hours.push({ hour: Number(this.clock(time).slice(0, 2)), position: time / end });
    }
    const every = TICK_HOURS.map((step) => hours.filter(({ hour }) => hour % step === 0));
    return every.find(({ length }) => length <= MAX_TICKS) ?? [];
  }

  #moment(time: number): Date {
    return new Date((this.#origin + time) * 1000);
  }
}
