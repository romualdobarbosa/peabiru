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
