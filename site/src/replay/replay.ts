import type { Layer } from "@deck.gl/core";
import { MapLibreOverlay } from "@deck.gl/maplibre";
import type { Map as MapLibreMap } from "maplibre-gl";
import { addCorridors } from "../layers/corridors";
import { TRAILS_BEFORE } from "../map";
import { BusFrame, tripRange } from "./buses";
import { ReplayClock } from "./clock";
import { paintBuses } from "./color";
import type { HourTrips } from "./decode";
import { type Carried, carryHeadings, headingsToCarry } from "./headings";
import { type HourState, HourStore } from "./hours";
import type { Indicators } from "./indicators";
import { busLayers, DIM, LIT, type Look, PLAIN, trailData, trailLayer } from "./layers";
import { loadTrips } from "./load-trips";
import { SLICE_SECONDS, sliceOf, trailsOfSlice } from "./slices";
import { type Manifest, readTimeline, type Segment, startTime } from "./timeline";
import {
  endedTrails,
  type RouteTrails,
  TRAIL_SECONDS,
  trailOpacity,
  trailsOfRoutes,
} from "./trails";

type TrailData = ReturnType<typeof trailData>;

const NO_TRAILS = trailData({
  pathStarts: new Uint32Array(1),
  positions: new Float32Array(0),
  seconds: new Float32Array(0),
  trailColors: new Uint8Array(0),
});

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

  /** The slices of trails that the last frame had: the one that shows and the next. */
  let slices: { from: HourTrips; slice: number; data: TrailData }[] = [];
  let ended: { turn: number; trails: RouteTrails; data: TrailData } | null = null;
  /** What the next hour takes from the one that is playing, found before the turn. */
  let carry: { from: HourTrips; to: HourTrips; carried: Carried[] } | null = null;
  /** What stands out. Its trails are found once for each choice and hour. */
  let highlighted: {
    routes: readonly number[];
    buses: BusFrame;
    trails: WeakMap<RouteTrails, TrailData>;
  } | null = null;
  let segment: Segment | null = null;
  let trips: HourTrips | undefined;
  let range: [number, number] = [0, 0];
  let hour: Replay["hour"] = { hour: clock.segment.hour, state: "loading" };
  let lastFrameMs = performance.now();
  let drawn = "";

  const trails = (id: string, data: TrailData, isVisible: boolean, look: Look): Layer =>
    trailLayer(id, data, clock.time, map.getZoom(), isVisible, TRAILS_BEFORE, look);

  /** The trails that stand out, if any, which are few and have the whole hour. */
  const litTrails = (id: string, from: RouteTrails | undefined, isVisible: boolean) => {
    if (!highlighted || !from) return null;
    let data = highlighted.trails.get(from);
    if (!data) {
      data = trailData(trailsOfRoutes(from, highlighted.routes));
      highlighted.trails.set(from, data);
    }
    return trails(`lit-${id}`, data, isVisible, LIT);
  };

  /**
   * The slice of the trails that is playing, and the next one, hidden, so that its data is
   * already on the GPU when it shows.
   */
  const sliceLayers = ({ file, end }: Segment, next: Segment): Layer[] => {
    const slice = sliceOf(clock.time);
    const isLast = (slice + 1) * SLICE_SECONDS >= end;
    const wanted = [
      { file, slice },
      isLast ? { file: next.file, slice: sliceOf(next.start) } : { file, slice: slice + 1 },
    ];
    // In the city view there are none, and nothing to prepare.
    const isNear = trailOpacity(map.getZoom()) > 0;
    const before = slices;
    slices = [];
    return wanted.flatMap(({ file, slice }, i) => {
      const from = isNear && store.get(file);
      // In a run that fits in a slice, the next one is the same.
      if (!from || slices.some((had) => had.from === from && had.slice === slice)) return [];
      const had = before.find((had) => had.from === from && had.slice === slice);
      const own = had ?? { from, slice, data: trailData(trailsOfSlice(from, slice)) };
      slices.push(own);
      // The copy takes a while, so the next one goes to the GPU only in the next frame.
      if (!had && i > 0) return [];
      return trails(`${file}-${slice}`, own.data, i === 0, highlighted ? DIM : PLAIN);
    });
  };

  /** What to carry from an hour to the next. It finds it only once. */
  const carriedTo = (from: HourTrips, to: HourTrips, turn: number): Carried[] => {
    if (carry?.from !== from || carry.to !== to) {
      carry = { from, to, carried: headingsToCarry(from, to, turn) };
    }
    return carry.carried;
  };

  /** Takes the trips of the part that is playing, if it or its data changed. */
  const enterSegment = (current: Segment): void => {
    const loaded = store.get(current.file);
    if (current === segment && loaded === trips) return;
    if (current !== segment) {
      const turn = current.start;
      const before = segment?.end === turn ? trips : undefined;
      const left = before && endedTrails(before, turn);
      ended = left ? { turn, trails: left, data: trailData(left) } : null;
      if (before && loaded) carryHeadings(loaded, carriedTo(before, loaded, turn));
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
        // The first layer of trails takes over 100 ms to prepare its program. This one does
        // it as the page opens, and not when the map comes closer or the hour turns.
        trails("none", NO_TRAILS, false, PLAIN),
        sliceLayers(segment!, nextSegment),
        litTrails(segment!.file, trips, true),
        nextSegment.file !== segment!.file &&
          litTrails(nextSegment.file, store.get(nextSegment.file), false),
        isFading && [
          trails("ended", ended!.data, true, highlighted ? DIM : PLAIN),
          litTrails("ended", ended!.trails, true),
        ],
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
    // Before the turn, because it takes too long for its frame.
    const next = store.get(nextSegment.file);
    if (trips && next && nextSegment.start === current.end) carriedTo(trips, next, current.end);
    else carry = null;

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
