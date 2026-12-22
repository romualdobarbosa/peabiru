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
  readonly #date: Intl.DateTimeFormat;

  constructor({ time_origin, time_zone: timeZone }: Pick<Manifest, "time_origin" | "time_zone">) {
    this.#origin = Date.parse(time_origin) / 1000;
    this.#time = new Intl.DateTimeFormat("pt-BR", {
      timeZone,
      hourCycle: "h23",
      hour: "2-digit",
      minute: "2-digit",
    });
    this.#date = new Intl.DateTimeFormat("pt-BR", {
      timeZone,
      day: "numeric",
      month: "long",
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

  /**
   * The days of a run that ends before the second `end`, to go after a verb: "em 18 de
   * dezembro de 2026", or "entre 21 e 22 de dezembro de 2026" if it goes past midnight.
   */
  dates(end: number): string {
    const first = this.#longDate(0);
    const last = this.#longDate(end - 1);
    if (first === last) return `em ${first}`;
    // What the two dates have in common, the month and the year or only the year, goes once.
    const [day, month, year] = first.split(" de ");
    const [, lastMonth, lastYear] = last.split(" de ");
    if (year !== lastYear) return `entre ${first} e ${last}`;
    return `entre ${month === lastMonth ? day : `${day} de ${month}`} e ${last}`;
  }

  /** The first of a month is an ordinal, which `Intl` does not write. */
  #longDate(time: number): string {
    return this.#date.format(this.#moment(time)).replace(/^1 /, "1º ");
  }

  #moment(time: number): Date {
    return new Date((this.#origin + Math.floor(time)) * 1000);
  }
}
