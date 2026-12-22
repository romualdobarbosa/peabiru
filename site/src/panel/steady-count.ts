/** How long the number on the screen can be wrong before the real one replaces it. */
export const STEADY_MS = 400;

/**
 * Keeps an exact count from flickering. At the end of a trip a bus leaves the count, and
 * comes back an instant later with the next trip.
 *
 * @param show Called with each number that goes to the screen.
 * @returns `write` takes the count of a frame. `reset` makes the next one show at once.
 */
export function steadyCount(show: (count: number) => void): {
  write: (count: number) => void;
  reset: () => void;
} {
  let shown = NaN;
  let latest = NaN;
  let timer: ReturnType<typeof setTimeout> | undefined;

  const stop = (): void => {
    clearTimeout(timer);
    timer = undefined;
  };
  const put = (): void => {
    stop();
    shown = latest;
    show(shown);
  };

  return {
    write(count) {
      latest = count;
      if (Number.isNaN(shown)) put();
      else if (count === shown) stop();
      // A timer, because with the replay paused there are no more frames.
      else timer ??= setTimeout(put, STEADY_MS);
    },
    reset() {
      stop();
      shown = NaN;
    },
  };
}
