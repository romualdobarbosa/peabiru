const STEP_SECONDS = 300;
const PAGE_SECONDS = 3600;

/** Returns where a key takes the time bar, or null if it is not one of its keys. */
export function seekByKey(key: string, time: number, end: number): number | null {
  const target = targetOf(key, time, end);
  return target === null ? null : Math.min(Math.max(target, 0), end - 1);
}

function targetOf(key: string, time: number, end: number): number | null {
  switch (key) {
    case "ArrowRight":
    case "ArrowUp":
      return time + STEP_SECONDS;
    case "ArrowLeft":
    case "ArrowDown":
      return time - STEP_SECONDS;
    case "PageUp":
      return time + PAGE_SECONDS;
    case "PageDown":
      return time - PAGE_SECONDS;
    case "Home":
      return 0;
    case "End":
      return end;
    default:
      return null;
  }
}
