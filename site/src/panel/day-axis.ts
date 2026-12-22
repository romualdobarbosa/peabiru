import { DAY_SECONDS, type Manifest, secondOfDay } from "../replay/timeline";

/** A part of the day, from 0 (0h) to 1 (24h). */
export interface Span {
  from: number;
  to: number;
}

/**
 * The day from 0h to 24h in São Paulo, which the charts and the time bar have as their
 * axis. It turns seconds of the run into seconds of the day, and back.
 */
export class DayAxis {
  /** The parts of the day that the run has. */
  readonly spans: Span[];
  /** Second of the day in which the run begins. */
  readonly #origin: number;
  readonly #end: number;

  /** @param end The second in which the run ends. */
  constructor(
    { time_origin, time_zone }: Pick<Manifest, "time_origin" | "time_zone">,
    end: number,
  ) {
    this.#origin = secondOfDay(new Date(time_origin), time_zone);
    this.#end = end;
    const from = this.#origin / DAY_SECONDS;
    const last = this.#origin + end;
    if (end >= DAY_SECONDS) this.spans = [{ from: 0, to: 1 }];
    else if (last <= DAY_SECONDS) this.spans = [{ from, to: last / DAY_SECONDS }];
    else this.spans = [{ from: 0, to: (last - DAY_SECONDS) / DAY_SECONDS }, { from, to: 1 }];
  }

  secondOfDay(time: number): number {
    return (this.#origin + time) % DAY_SECONDS;
  }

  /**
   * Returns the second of the run at a second of the day. If the run has it twice, it is
   * the first one. If the run does not have it, it is the closest one on the axis.
   */
  timeAt(second: number): number {
    const inDay = Math.min(Math.max(second, 0), DAY_SECONDS - 1);
    const time = (inDay - this.#origin + DAY_SECONDS) % DAY_SECONDS;
    if (time < this.#end) return time;
    // Both ends of the run are the edges of what is missing, or of what there is.
    const last = this.#end - 1;
    const distanceTo = (edge: number) => Math.abs(this.secondOfDay(edge) - inDay);
    return distanceTo(0) <= distanceTo(last) ? 0 : last;
  }
}
