/** A rectangle of the screen, in pixels from its top left corner. */
export type Box = Pick<DOMRect, "left" | "top" | "right" | "bottom">;

/** How much of each side of the map is taken. */
export interface Padding {
  top: number;
  right: number;
  bottom: number;
  left: number;
}

export function isInside({ x, y }: { x: number; y: number }, box: Box): boolean {
  return x >= box.left && x <= box.right && y >= box.top && y <= box.bottom;
}

/**
 * Returns the padding that puts the center of the map in the middle of what the panel leaves
 * free: beside it or above it, whichever has more room.
 */
export function paddingFor(panel: Box, view: { width: number; height: number }): Padding {
  const beside = (view.width - panel.right) * view.height;
  const above = view.width * panel.top;
  return beside >= above
    ? { top: 0, right: 0, bottom: 0, left: panel.right }
    : { top: 0, right: 0, bottom: view.height - panel.top, left: 0 };
}

/** Where something fits whole. Some of the boxes may be empty, with no room at all. */
export interface FreeBoxes {
  /** Out of the panel and of the legend too, beside each or on the other side of it. */
  clear: Box[];
  /** Out of the panel, with the place of the legend counted as free. */
  whole: Box[];
}

/**
 * Returns the places that the panel leaves, beside it and above it.
 *
 * @param legend In the top right corner. Its distances from the top and from the right are
 *   what the screen keeps for its own edges and for the attribution over the legend.
 */
export function freeBoxes(
  panel: Box,
  legend: Box,
  view: { width: number; height: number },
): FreeBoxes {
  const edge = view.width - legend.right;
  const screen = { left: edge, top: legend.top, right: legend.right, bottom: view.height - edge };
  const whole = [
    { ...screen, left: panel.right },
    { ...screen, bottom: panel.top },
  ];
  const clear = whole.flatMap((box) => [
    { ...box, right: legend.left },
    { ...box, top: legend.bottom },
  ]);
  return { clear, whole };
}
