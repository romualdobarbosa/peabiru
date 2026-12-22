/** Longer than this between two taps, and they are not a double tap. */
export const DOUBLE_TAP_MS = 300;

/**
 * Tells a tap from the double tap that zooms the map. The action waits until no other tap
 * can come, and the second one of a pair does nothing.
 *
 * @returns `press` is for any finger or button that goes down, and `tap` for a tap that ended.
 */
export function loneTap(action: () => void): { press: () => void; tap: () => void } {
  let timer: ReturnType<typeof setTimeout> | undefined;
  let isSecond = false;
  return {
    press() {
      isSecond = timer !== undefined;
      clearTimeout(timer);
      timer = undefined;
    },
    tap() {
      if (isSecond) return;
      clearTimeout(timer);
      timer = setTimeout(() => {
        timer = undefined;
        action();
      }, DOUBLE_TAP_MS);
    },
  };
}
