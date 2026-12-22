import { formatCount } from "./format";

const HUNDRED = 100;
/** How far the count goes from the hundred on the screen before another one replaces it. */
const MAX_DISTANCE = 70;

/** A count as it is written: "cerca de" and "8.700", or nothing and "0". */
export interface CountText {
  hedge: string;
  value: string;
}

/**
 * Rounds the buses on the move to the closest hundred. The real count changes at almost
 * every frame, and near the middle of two hundreds the plain rounding would flicker.
 */
export class BusCount {
  #shown = NaN;

  write(count: number): CountText {
    if (count === 0) return { hedge: "", value: "0" };
    if (count < HUNDRED) return { hedge: "menos de", value: formatCount(HUNDRED) };
    if (!(Math.abs(count - this.#shown) <= MAX_DISTANCE)) {
      this.#shown = Math.round(count / HUNDRED) * HUNDRED;
    }
    return { hedge: "cerca de", value: formatCount(this.#shown) };
  }
}
