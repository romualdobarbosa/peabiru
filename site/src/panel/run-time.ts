import type { Manifest } from "../replay/timeline";

const MINUTE = 60;

/** Writes the seconds of the run as dates and times of São Paulo, not of the browser. */
export class RunTime {
  /**
   * Second zero of the run, in seconds of Unix time. It is so large that adding a fraction
   * of a second to it may round up to the next one, so only whole seconds are added.
   */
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
    return Math.floor((this.#origin + Math.floor(time)) / MINUTE);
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

  #moment(time: number): Date {
    return new Date((this.#origin + Math.floor(time)) * 1000);
  }
}
