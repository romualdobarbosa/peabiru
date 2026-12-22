import type { Layer } from "@deck.gl/core";
import { MapLibreOverlay } from "@deck.gl/maplibre";
import type { Map as MapLibreMap } from "maplibre-gl";
import { addCorridors } from "../layers/corridors";
import { TRAILS_BEFORE } from "../map";
import { BusFrame, tripRange } from "./buses";
import { openingSpeed, ReplayClock } from "./clock";
import { paintBuses } from "./color";
import type { HourTrips } from "./decode";
import { carryHeadings } from "./headings";
import { type HourState, HourStore } from "./hours";
import type { Indicators } from "./indicators";
import { busLayers, trailData, trailLayer } from "./layers";
import { loadTrips } from "./load-trips";
import { type Manifest, readTimeline, type Segment, startTime } from "./timeline";
import { endedTrails, TRAIL_SECONDS } from "./trails";

/** The replay, as the panel, the tooltip and the search see it. */
export interface Replay {
  /** Play, pause, speed and time. What changes here shows in the next frame. */
  readonly clock: ReplayClock;
  /** The second in which the run ends, for the time bar. */
  readonly end: number;
  /** The buses of the last frame. The same object always, with its arrays reused. */
  readonly buses: BusFrame;
  /** The hour that `buses` refers to, or none while it is not there. */
  readonly trips: HourTrips | undefined;
  /** The hour that is playing, or that the clock waits for, and if its data is there. */
  readonly hour: { hour: number; state: HourState };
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
  const prefersReducedMotion = matchMedia("(prefers-reduced-motion: reduce)").matches;
  clock.speed = openingSpeed(prefersReducedMotion);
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

  /** One for each hour in memory, which goes with it. */
  const trailsOf = new WeakMap<HourTrips, ReturnType<typeof trailData>>();
  let ended: { turn: number; data: ReturnType<typeof trailData> } | null = null;
  let segment: Segment | null = null;
  let trips: HourTrips | undefined;
  let range: [number, number] = [0, 0];
  let hour: Replay["hour"] = { hour: clock.segment.hour, state: "loading" };
  let lastFrameMs = performance.now();
  let drawn = "";

  const hourTrails = (file: string, isVisible: boolean): Layer | null => {
    const loaded = store.get(file);
    if (!loaded) return null;
    let data = trailsOf.get(loaded);
    if (!data) trailsOf.set(loaded, (data = trailData(loaded)));
    return trailLayer(file, data, clock.time, map.getZoom(), isVisible, TRAILS_BEFORE);
  };

  /** Takes the trips of the part that is playing, if it or its data changed. */
  const enterSegment = (current: Segment): void => {
    const loaded = store.get(current.file);
    if (current === segment && loaded === trips) return;
    if (current !== segment) {
      const turn = current.start;
      const before = segment?.end === turn ? trips : undefined;
      ended = before ? { turn, data: trailData(endedTrails(before, turn)) } : null;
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
    } else buses.clear();
    const isFading = ended && time >= ended.turn && time < ended.turn + TRAIL_SECONDS;
    overlay.setProps({
      layers: [
        hourTrails(segment!.file, true),
        // Hidden, so that its data is already on the GPU at the turn.
        nextSegment.file !== segment!.file && hourTrails(nextSegment.file, false),
        isFading && trailLayer("ended", ended!.data, time, zoom, true, TRAILS_BEFORE),
        ...busLayers(buses, zoom),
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
    get trips() {
      return trips;
    },
    get hour() {
      return hour;
    },
    onFrame: (listener) => listeners.push(listener),
  };
}
