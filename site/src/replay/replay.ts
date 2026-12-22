import type { Layer } from "@deck.gl/core";
import { MapLibreOverlay } from "@deck.gl/maplibre";
import type { Map as MapLibreMap } from "maplibre-gl";
import { addCorridors } from "../layers/corridors";
import { TRAILS_BEFORE } from "../map";
import { BusFrame, tripRange } from "./buses";
import { ReplayClock } from "./clock";
import { paintBuses } from "./color";
import type { HourTrips } from "./decode";
import { carryHeadings } from "./headings";
import { type HourState, HourStore } from "./hours";
import type { Indicators } from "./indicators";
import { busLayers, DIM, LIT, type Look, PLAIN, trailData, trailLayer } from "./layers";
import { loadTrips } from "./load-trips";
import { type Manifest, readTimeline, type Segment, startTime } from "./timeline";
import { endedTrails, type RouteTrails, TRAIL_SECONDS, trailsOfRoutes } from "./trails";

/** The replay, as the panel, the tooltip and the search see it. */
export interface Replay {
  /** Play, pause, speed and time. What changes here shows in the next frame. */
  readonly clock: ReplayClock;
  /** The second in which the run ends, for the time bar. */
  readonly end: number;
  /** The buses of the last frame. The same object always, with its arrays reused. */
  readonly buses: BusFrame;
  /** Those of `buses` that stand out, in the same way, or null when no line is chosen. */
  readonly lit: BusFrame | null;
  /** The hour that `buses` refers to, or none while it is not there. */
  readonly trips: HourTrips | undefined;
  /** The hour that is playing, or that the clock waits for, and if its data is there. */
  readonly hour: { hour: number; state: HourState };
  /**
   * Makes the buses of some routes stand out, and all the others go dim. With null they
   * are all the same again.
   *
   * @param routes Positions in `routes.json`, which are the same in every hour.
   */
  highlight(routes: readonly number[] | null): void;
  /** Calls the listener after each frame in which something changed. */
  onFrame(listener: () => void): void;
}

/** Begins the replay on the map, at the time of day of who visits. */
export function startReplay(
  map: MapLibreMap,
  manifest: Manifest,
  dataUrl: string,
  loadingIndicators: Promise<Indicators>,
): Replay {
  const { segments, end } = readTimeline(manifest);
  const clock = new ReplayClock(segments, startTime(manifest, new Date()));
  addCorridors(map, `${dataUrl}reference.json`, TRAILS_BEFORE);

  // Without the speed of the city there is nothing to compare with, but the buses still run.
  let indicators: Indicators | null = null;
  const indicatorsLoaded = loadingIndicators.then(
    (loaded) => (indicators = loaded),
    (error: unknown) => console.warn("Peabiru:", error),
  );
  const cityKmhOf = (hour: number): number | null => indicators?.hours[hour]!.speed_kmh ?? null;
  const store = new HourStore(async (file, signal) => {
    await indicatorsLoaded;
    signal.throwIfAborted();
    const { hour } = segments.find((segment) => segment.file === file)!;
    return loadTrips(`${dataUrl}${file}`, manifest.bounds, cityKmhOf(hour), signal);
  });
  const buses = new BusFrame();
  const overlay = new MapLibreOverlay({ interleaved: true, layers: [] });
  map.addControl(overlay);
  const listeners: (() => void)[] = [];

  /** The data of the trails of each hour in memory, which goes with it. */
  const allTrails = new WeakMap<RouteTrails, ReturnType<typeof trailData>>();
  let ended: { turn: number; trails: RouteTrails } | null = null;
  /** What stands out. Its trails are found once for each choice and hour. */
  let highlighted: {
    routes: readonly number[];
    buses: BusFrame;
    trails: WeakMap<RouteTrails, ReturnType<typeof trailData>>;
  } | null = null;
  let segment: Segment | null = null;
  let trips: HourTrips | undefined;
  let range: [number, number] = [0, 0];
  let hour: Replay["hour"] = { hour: clock.segment.hour, state: "loading" };
  let lastFrameMs = performance.now();
  let drawn = "";

  /** The trails of an hour, and over them those that stand out. */
  const trailLayers = (id: string, trails: RouteTrails, isVisible: boolean): Layer[] => {
    const layer = (name: string, data: ReturnType<typeof trailData>, look: Look): Layer =>
      trailLayer(name, data, clock.time, map.getZoom(), isVisible, TRAILS_BEFORE, look);
    let data = allTrails.get(trails);
    if (!data) allTrails.set(trails, (data = trailData(trails)));
    if (!highlighted) return [layer(id, data, PLAIN)];
    let lit = highlighted.trails.get(trails);
    if (!lit) {
      lit = trailData(trailsOfRoutes(trails, highlighted.routes));
      highlighted.trails.set(trails, lit);
    }
    return [layer(id, data, DIM), layer(`lit-${id}`, lit, LIT)];
  };

  const hourTrails = (file: string, isVisible: boolean): Layer[] => {
    const loaded = store.get(file);
    return loaded ? trailLayers(file, loaded, isVisible) : [];
  };

  /** Takes the trips of the part that is playing, if it or its data changed. */
  const enterSegment = (current: Segment): void => {
    const loaded = store.get(current.file);
    if (current === segment && loaded === trips) return;
    if (current !== segment) {
      const turn = current.start;
      const before = segment?.end === turn ? trips : undefined;
      ended = before ? { turn, trails: endedTrails(before, turn) } : null;
      if (before && loaded) carryHeadings(before, loaded, turn);
    }
    segment = current;
    trips = loaded;
    if (!loaded) return;
    const parts = segments.filter(({ file }) => file === current.file);
    range = tripRange(loaded, parts, parts.indexOf(current));
  };

  const draw = (): void => {
    const { time, nextSegment } = clock;
    const zoom = map.getZoom();
    if (trips) {
      buses.update(trips, range, time, end);
      paintBuses(buses, trips, time, cityKmhOf(segment!.hour));
      highlighted?.buses.keepRoutes(buses, trips.routes, highlighted.routes);
    } else {
      buses.clear();
      highlighted?.buses.clear();
    }
    const isFading = ended && time >= ended.turn && time < ended.turn + TRAIL_SECONDS;
    overlay.setProps({
      layers: [
        hourTrails(segment!.file, true),
        // Hidden, so that its data is already on the GPU at the turn.
        nextSegment.file !== segment!.file && hourTrails(nextSegment.file, false),
        isFading && trailLayers("ended", ended!.trails, true),
        busLayers("buses", buses, zoom, highlighted ? DIM : PLAIN),
        highlighted && busLayers("lit-buses", highlighted.buses, zoom, LIT),
      ],
    });
  };

  const frame = (nowMs: number): void => {
    requestAnimationFrame(frame);
    clock.advance(nowMs - lastFrameMs, ({ file }) => store.state(file) !== "loading");
    lastFrameMs = nowMs;
    const { segment: current, nextSegment } = clock;
    enterSegment(current);
    store.want([current.file, nextSegment.file], nowMs);

    const awaited = clock.waitingFor ?? current;
    hour = { hour: awaited.hour, state: store.state(awaited.file) };
    const isNextLoaded = store.state(nextSegment.file) === "ready";
    const now = [clock.time, map.getZoom(), !!trips, isNextLoaded, ...Object.values(hour)].join();
    if (now === drawn) return;
    drawn = now;
    draw();
    for (const listener of listeners) listener();
  };
  requestAnimationFrame(frame);

  return {
    clock,
    end,
    buses,
    get lit() {
      return highlighted?.buses ?? null;
    },
    get trips() {
      return trips;
    },
    get hour() {
      return hour;
    },
    highlight(routes) {
      highlighted = routes && { routes, buses: new BusFrame(), trails: new WeakMap() };
      // The next frame draws, with the replay paused too.
      drawn = "";
    },
    onFrame: (listener) => listeners.push(listener),
  };
}
