import type { Map as MapLibreMap, MapMouseEvent } from "maplibre-gl";
import type { BusFrame } from "./buses";
import { isAtTerminal } from "./color";
import type { HourTrips } from "./decode";
import type { Replay } from "./replay";
import { loadRoutes, type Route } from "./routes";
import { stoppedSeconds, WINDOW_SECONDS, windowSpeedKmh } from "./speed";
import "./tooltip.css";

/** How far from the pointer a bus can be. In the city view it is a dot of 2 px. */
const MOUSE_RADIUS_PX = 10;
const TOUCH_RADIUS_PX = 20;
/** Between the bus and the tooltip. */
const GAP_PX = 12;
/** Between the tooltip and the edges of the screen. */
const MARGIN_PX = 8;

interface Point {
  x: number;
  y: number;
}

interface Size {
  width: number;
  height: number;
}

/** What is taken in the top right corner of the screen. */
type Corner = Pick<DOMRect, "left" | "bottom">;

/** What `MapLibreMap` does between the screen and the coordinates. */
interface Projection {
  project(lngLat: [number, number]): Point;
  unproject(point: [number, number]): { lng: number; lat: number };
}

/** The texts of the tooltip. One that has nothing to say is empty. */
export interface BusTip {
  line: string;
  destination: string;
  terminal: string;
  speed: string;
  stopped: string;
}

const wholeNumber = new Intl.NumberFormat("pt-BR", { maximumFractionDigits: 0 });

/**
 * Writes what the tooltip says of a bus.
 *
 * @param point The last point that the bus went through, as in `BusFrame.points`.
 * @param routes From `loadRoutes`, or null while they are not there.
 */
export function describeBus(
  trips: HourTrips,
  trip: number,
  point: number,
  time: number,
  routes: Route[] | null,
): BusTip {
  const route = routes?.[trips.routes[trip]!];
  const isTerminal = isAtTerminal(trips, trip, point, time);
  return {
    line: route ? `Linha ${route.route_id}` : "Ônibus",
    destination: route?.headsign ? `Sentido ${route.headsign}` : "",
    terminal: isTerminal ? "Na ponta da linha" : "",
    speed: isTerminal ? "" : speedText(windowSpeedKmh(trips, trip, point, time)),
    stopped: stoppedText(trips, trip, point, time),
  };
}

function speedText(kmh: number | null): string {
  if (kmh === null) return "Sem dados pra medir a velocidade";
  return `${wholeNumber.format(kmh)} km/h nos últimos ${WINDOW_SECONDS / 60} min`;
}

function stoppedText(trips: HourTrips, trip: number, point: number, time: number): string {
  const stopped = stoppedSeconds(trips, trip, point, time);
  if (stopped === 0) return "";
  // It was already standing at the first point of the file, so nobody knows since when.
  const isLeast = stopped === time - trips.seconds[trips.tripStarts[trip]!]!;
  const minutes = Math.floor(stopped / 60);
  if (minutes === 0) return isLeast ? "Parado" : "Parado há menos de 1 min";
  return `Parado há ${isLeast ? "pelo menos " : ""}${durationText(minutes)}`;
}

function durationText(minutes: number): string {
  if (minutes < 60) return `${minutes} min`;
  const rest = minutes % 60;
  return `${Math.floor(minutes / 60)} h${rest ? ` ${rest} min` : ""}`;
}

/**
 * Returns the index in the frame of the bus closest to a place of the screen, or -1 if
 * there is none within the radius.
 *
 * The box around the place, in coordinates, leaves only a few buses to project. It holds
 * with the map turned or tilted too.
 */
export function nearestBus(
  { count, positions }: BusFrame,
  map: Projection,
  { x, y }: Point,
  radius: number,
): number {
  const corners = [
    map.unproject([x - radius, y - radius]),
    map.unproject([x + radius, y - radius]),
    map.unproject([x - radius, y + radius]),
    map.unproject([x + radius, y + radius]),
  ];
  const west = Math.min(...corners.map(({ lng }) => lng));
  const east = Math.max(...corners.map(({ lng }) => lng));
  const south = Math.min(...corners.map(({ lat }) => lat));
  const north = Math.max(...corners.map(({ lat }) => lat));

  let nearest = -1;
  let shortest = radius;
  for (let bus = 0; bus < count; bus++) {
    const lon = positions[bus * 2]!;
    const lat = positions[bus * 2 + 1]!;
    if (lon < west || lon > east || lat < south || lat > north) continue;
    const place = map.project([lon, lat]);
    const distance = Math.hypot(place.x - x, place.y - y);
    // Of two in the same place, the last one is drawn on top.
    if (distance > shortest) continue;
    nearest = bus;
    shortest = distance;
  }
  return nearest;
}

/**
 * Finds a bus of another file among those of the frame, and returns its index or -1.
 *
 * Two files in a row have in common the points of a trip around the turn, up to the last
 * one of the first file. So the bus is the same if the route is, and if all the points
 * that the new file has until that one are also in the other.
 */
export function findAgain(
  buses: BusFrame,
  trips: HourTrips,
  before: HourTrips,
  tripBefore: number,
): number {
  const begin = before.tripStarts[tripBefore]!;
  const last = before.tripStarts[tripBefore + 1]! - 1;
  const { tripStarts, seconds, positions, routes } = trips;

  const isSamePoint = (point: number, pointBefore: number): boolean =>
    seconds[point] === before.seconds[pointBefore] &&
    positions[point * 2] === before.positions[pointBefore * 2] &&
    positions[point * 2 + 1] === before.positions[pointBefore * 2 + 1];

  for (let bus = 0; bus < buses.count; bus++) {
    const trip = buses.trips[bus]!;
    if (routes[trip] !== before.routes[tripBefore]) continue;
    const first = tripStarts[trip]!;
    const after = tripStarts[trip + 1]!;
    for (let i = first; i < after && seconds[i]! <= before.seconds[last]!; i++) {
      let back = 0;
      while (first <= i - back && begin <= last - back && isSamePoint(i - back, last - back)) back++;
      if (i - back < first) return bus;
    }
  }
  return -1;
}

/**
 * Returns where the tooltip goes: beside the bus, always inside the screen, and never over
 * the legend in the top right corner.
 */
export function placeTip(bus: Point, size: Size, view: Size, legend?: Corner): Point {
  const along = (at: number, length: number, room: number): number => {
    const isOutside = at + GAP_PX + length > room - MARGIN_PX;
    const start = isOutside ? at - GAP_PX - length : at + GAP_PX;
    return Math.max(Math.min(start, room - MARGIN_PX - length), MARGIN_PX);
  };
  const x = along(bus.x, size.width, view.width);
  const y = along(bus.y, size.height, view.height);
  if (!legend || x + size.width <= legend.left || y >= legend.bottom) return { x, y };
  const beside = legend.left - MARGIN_PX - size.width;
  return beside >= MARGIN_PX ? { x: beside, y } : { x, y: legend.bottom + MARGIN_PX };
}

/**
 * Shows what a bus is doing when the mouse goes over it, or with a click or a touch.
 *
 * The mouse only peeks: the tooltip closes when it moves away. A click or a touch holds
 * the bus until one outside, or Escape. In both the tooltip goes along with the bus, and
 * closes when it leaves the screen or its trip ends.
 *
 * @param routesUrl Where `routes.json` is, from the page.
 * @param legend What the tooltip does not go over, in the top right corner.
 */
export function startTooltip(
  map: MapLibreMap,
  replay: Replay,
  routesUrl: string,
  legend: HTMLElement,
): void {
  const { buses, clock } = replay;
  const box = document.createElement("div");
  box.id = "bus-tip";
  box.hidden = true;
  const rows = {} as Record<keyof BusTip, HTMLParagraphElement>;
  for (const name of ["line", "destination", "terminal", "speed", "stopped"] as const) {
    rows[name] = document.createElement("p");
    rows[name].className = name;
    box.append(rows[name]);
  }
  document.body.append(box);

  /** The bus that the tooltip follows: a trip, and the file that it is in. */
  let followed: { trips: HourTrips; trip: number } | null = null;
  let isHeld = false;
  let routes: Route[] | null = null;
  let areRoutesAsked = false;
  let haveBusesShown = false;
  let shown = "";
  let size: Size = { width: 0, height: 0 };

  const askRoutes = (): void => {
    if (areRoutesAsked) return;
    areRoutesAsked = true;
    loadRoutes(routesUrl).then(
      (loaded) => {
        routes = loaded;
        update();
      },
      (error: unknown) => {
        console.warn("Peabiru:", error);
        // The next bus that opens tries again.
        areRoutesAsked = false;
      },
    );
  };

  const close = (): void => {
    followed = null;
    isHeld = false;
    box.hidden = true;
  };

  const open = (bus: number): void => {
    const trip = buses.trips[bus]!;
    // The mouse moves many times over the same bus.
    if (trip !== followed?.trip) askRoutes();
    followed = { trips: replay.trips!, trip };
    update();
  };

  /** Returns the index in the frame of the bus that the tooltip follows, or -1. */
  const findFollowed = (): number => {
    const { trips } = replay;
    if (!followed || !trips) return -1;
    if (trips === followed.trips) {
      return buses.trips.subarray(0, buses.count).indexOf(followed.trip);
    }
    const bus = findAgain(buses, trips, followed.trips, followed.trip);
    if (bus >= 0) followed = { trips, trip: buses.trips[bus]! };
    return bus;
  };

  const update = (): void => {
    if (!followed) return;
    const bus = findFollowed();
    if (bus < 0) return close();
    const { clientWidth: width, clientHeight: height } = map.getContainer();
    const place = map.project([buses.positions[bus * 2]!, buses.positions[bus * 2 + 1]!]);
    if (place.x < 0 || place.y < 0 || place.x > width || place.y > height) return close();

    const { trips, trip } = followed;
    const tip = describeBus(trips, trip, buses.points[bus]!, clock.time, routes);
    const text = Object.values(tip).join("\n");
    if (text !== shown || box.hidden) {
      for (const name of Object.keys(rows) as (keyof BusTip)[]) rows[name].textContent = tip[name];
      box.hidden = false;
      shown = text;
      size = { width: box.offsetWidth, height: box.offsetHeight };
    }
    const { x, y } = placeTip(place, size, { width, height }, legend.getBoundingClientRect());
    box.style.transform = `translate(${Math.round(x)}px, ${Math.round(y)}px)`;
  };

  map.on("mousemove", ({ point, originalEvent }: MapMouseEvent) => {
    // With a button down, the mouse is dragging the map.
    if (originalEvent.buttons !== 0) return;
    const bus = nearestBus(buses, map, point, MOUSE_RADIUS_PX);
    map.getCanvas().style.cursor = bus < 0 ? "" : "pointer";
    if (isHeld) return;
    if (bus < 0) close();
    else open(bus);
  });
  map.on("mouseout", () => {
    if (!isHeld) close();
  });
  // MapLibre does not send it at the end of a drag.
  map.on("click", ({ point, originalEvent }: MapMouseEvent) => {
    const isTouch = (originalEvent as PointerEvent).pointerType === "touch";
    const bus = nearestBus(buses, map, point, isTouch ? TOUCH_RADIUS_PX : MOUSE_RADIUS_PX);
    if (bus < 0) return close();
    isHeld = true;
    open(bus);
  });
  document.addEventListener("keydown", ({ key }) => {
    if (key === "Escape") close();
  });
  // The map also moves while the replay is paused.
  map.on("move", update);
  replay.onFrame(() => {
    // Only when the first buses are already on the map, so as not to delay them.
    if (!haveBusesShown && buses.count > 0) {
      haveBusesShown = true;
      askRoutes();
    }
    update();
  });
}
