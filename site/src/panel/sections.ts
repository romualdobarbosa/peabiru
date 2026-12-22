import { byId } from "./dom";

/** Returns the section that is open after a click on the button of one of them. */
export function sectionAfter(clicked: string, open: string | null): string | null {
  return clicked === open ? null : clicked;
}

/**
 * Makes the buttons of the panel open and close their sections, one at a time. Each button
 * names its section in `aria-controls`.
 *
 * @returns Says if a section, by its id, is open.
 */
export function startSections(): (id: string) => boolean {
  const body = byId("panel-body", HTMLElement);
  const sections = [...body.querySelectorAll<HTMLButtonElement>("button[aria-controls]")].map(
    (button) => ({ button, section: byId(button.getAttribute("aria-controls")!, HTMLElement) }),
  );
  let open: string | null = null;

  for (const { button: clicked, section: { id } } of sections) {
    clicked.addEventListener("click", () => {
      open = sectionAfter(id, open);
      for (const { button, section } of sections) {
        const isOpen = section.id === open;
        button.ariaExpanded = String(isOpen);
        section.hidden = !isOpen;
      }
      body.scrollTop = 0;
    });
  }
  return (id) => id === open;
}
