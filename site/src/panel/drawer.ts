import { byId } from "./dom";
import type { Box } from "./free-space";

/** A phone lying down. The same as in panel.css and main.css. */
const SIDE = "(orientation: landscape) and (max-height: 500px)";
/** Where the panel opens and closes: phones, standing or lying down. */
export const COMPACT = `(max-width: 640px), ${SIDE}`;

/** The part of the panel over the time controls, which on phones can be put away. */
export interface Drawer {
  /** Says if it is in sight. On a wide screen it always is. */
  readonly isOpen: boolean;
  /** The part of the screen that the panel covers, or will cover while it is not shown. */
  box(): Box;
  /** The same, but while someone searches it is the place that the panel goes back to. */
  restingBox(): Box;
  /** Leaves only the time controls. On a wide screen it does nothing. */
  close(): void;
  /** Calls the listener when what `box` returns may be another, with the replay paused too. */
  onResize(listener: () => void): void;
  /** Calls the listener when the panel goes to another place, as when the phone turns. */
  onMove(listener: () => void): void;
}

/** Connects the button that opens and closes the panel on phones. The page begins open. */
export function startDrawer(): Drawer {
  const panel = byId("panel", HTMLElement);
  const body = byId("panel-body", HTMLElement);
  const timeBar = byId("time-bar", HTMLElement);
  const button = byId("drawer-button", HTMLButtonElement);
  const compact = matchMedia(COMPACT);
  const listeners: (() => void)[] = [];
  let isWanted = true;

  const isOpen = (): boolean => isWanted || !compact.matches;

  const show = (): void => {
    // Before `inert`, which would drop the focus.
    if (!isOpen() && body.contains(document.activeElement)) button.focus();
    body.inert = !isOpen();
    panel.classList.toggle("closed", !isOpen());
    button.ariaExpanded = String(isOpen());
    for (const listener of listeners) listener();
  };

  const set = (isNowWanted: boolean): void => {
    isWanted = isNowWanted;
    show();
  };

  button.addEventListener("click", () => set(!isWanted));
  compact.addEventListener("change", show);

  const box = (): Box => {
    const { hidden } = panel;
    panel.hidden = false;
    // Closed, the panel keeps its height, but only the time bar is there to be seen.
    const rect = (isOpen() ? panel : timeBar).getBoundingClientRect();
    panel.hidden = hidden;
    return rect;
  };

  return {
    get isOpen() {
      return isOpen();
    },
    box,
    restingBox() {
      const isSearching = panel.classList.contains("searching");
      panel.classList.remove("searching");
      const resting = box();
      panel.classList.toggle("searching", isSearching);
      return resting;
    },
    close() {
      if (compact.matches) set(false);
    },
    onResize(listener) {
      listeners.push(listener);
      // A section of the body that opens or closes.
      new ResizeObserver(listener).observe(panel);
    },
    onMove(listener) {
      for (const query of [compact, matchMedia(SIDE)]) query.addEventListener("change", listener);
    },
  };
}
