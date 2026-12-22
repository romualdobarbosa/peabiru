import { DAY_SECONDS } from "../replay/timeline";

const STEP_SECONDS = 300;
const PAGE_SECONDS = 3600;

/**
 * Returns the second of the day to which a key takes the time bar, or null if it is not
 * one of its keys. As in any slider, the ends of the bar stop it.
 */
export function seekByKey(key: string, second: number): number | null {
  const target = targetOf(key, second);
  return target === null ? null : Math.min(Math.max(target, 0), DAY_SECONDS - 1);
}

function targetOf(key: string, second: number): number | null {
  switch (key) {
    case "ArrowRight":
    case "ArrowUp":
      return second + STEP_SECONDS;
    case "ArrowLeft":
    case "ArrowDown":
      return second - STEP_SECONDS;
    case "PageUp":
      return second + PAGE_SECONDS;
    case "PageDown":
      return second - PAGE_SECONDS;
    case "Home":
      return 0;
    case "End":
      return DAY_SECONDS;
    default:
      return null;
  }
}
