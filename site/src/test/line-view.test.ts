import { describe, expect, it, vi } from "vitest";
import type { Box } from "../panel/free-space";
import {
  type Camera,
  cameraFor,
  LINE_MAX_ZOOM,
  pointsOfRoutes,
  startLineView,
  type View,
} from "../panel/line-view";
import { makeTrips } from "./make-trips";

const VIEW: View = {
  width: 1600,
  height: 900,
  padding: { top: 0, right: 0, bottom: 0, left: 352 },
  bearing: 0,
  pitch: 0,
  fov: 36.87,
};
const WHOLE: Box = { left: 352, top: 16, right: 1584, bottom: 884 };
const ROOM = {
  clear: [
    { ...WHOLE, right: 1384 },
    { ...WHOLE, top: 176 },
  ],
  whole: [WHOLE],
};
const LONG = [-46.75, -23.7, -46.6, -23.55, -46.5, -23.5];
const SHORT = [-46.63, -23.55, -46.629, -23.549];

/** Where the camera puts a point on the screen, found the other way around. */
function project([lon, lat]: number[], { center, zoom }: Camera, view: View): [number, number] {
  const world = 512 * 2 ** zoom;
  const mercatorY = (degrees: number) =>
    -Math.log(Math.tan(Math.PI / 4 + (degrees * Math.PI) / 360)) / (2 * Math.PI);
  const dx = ((lon! - center[0]) / 360) * world;
  const dy = (mercatorY(lat!) - mercatorY(center[1])) * world;
  const turn = (-view.bearing * Math.PI) / 180;
  const x = dx * Math.cos(turn) - dy * Math.sin(turn);
  const y = dx * Math.sin(turn) + dy * Math.cos(turn);
  const tilt = (view.pitch * Math.PI) / 180;
  const distance = view.height / 2 / Math.tan((view.fov * Math.PI) / 360);
  const scale = distance / (distance - y * Math.sin(tilt));
  const { left, right, top, bottom } = view.padding;
  return [
    (left + view.width - right) / 2 + x * scale,
    (top + view.height - bottom) / 2 + y * Math.cos(tilt) * scale,
  ];
}

function expectInside(points: number[], camera: Camera, view: View, box: Box): void {
  for (let i = 0; i < points.length; i += 2) {
    const [x, y] = project(points.slice(i, i + 2), camera, view);
    expect(x).toBeGreaterThanOrEqual(box.left);
    expect(x).toBeLessThanOrEqual(box.right);
    expect(y).toBeGreaterThanOrEqual(box.top);
    expect(y).toBeLessThanOrEqual(box.bottom);
  }
}

describe("pointsOfRoutes", () => {
  it("takes the points of both ways of the line, and of no other", () => {
    const trips = makeTrips([
      [
        [0, 1, 10],
        [9, 2, 20],
      ],
      [[0, 3, 30]],
      [[0, 4, 40]],
    ]);
    trips.routes.set([7, 5, 8]);
    expect(pointsOfRoutes(trips, [7, 8])).toEqual([1, 10, 2, 20, 4, 40]);
    expect(pointsOfRoutes(trips, [6])).toEqual([]);
  });
});

describe("cameraFor", () => {
  it("stops at the maximum zoom with a short line, or with a bus that does not move", () => {
    expect(cameraFor(SHORT, ROOM, VIEW)!.zoom).toBe(LINE_MAX_ZOOM);
    const stopped = [-46.63, -23.55];
    const camera = cameraFor(stopped, ROOM, VIEW)!;
    expect(camera.zoom).toBe(LINE_MAX_ZOOM);
    // In the middle of the larger of the two places clear of the legend: beside it.
    const [x, y] = project(stopped, camera, VIEW);
    expect(x).toBeCloseTo((352 + 1384) / 2);
    expect(y).toBeCloseTo(450);
  });

  it("goes further to show the whole of a long line, out of the panel and of the legend", () => {
    const camera = cameraFor(LONG, ROOM, VIEW)!;
    expect(camera.zoom).toBeLessThan(LINE_MAX_ZOOM);
    expect(camera.zoom).toBeGreaterThan(10);
    expectInside(LONG, camera, VIEW, ROOM.clear[0]!);
  });

  it("does not depend on the padding that the map has", () => {
    const other = { ...VIEW, padding: { top: 0, right: 0, bottom: 300, left: 0 } };
    const camera = cameraFor(LONG, ROOM, other)!;
    expect(camera.zoom).toBeCloseTo(cameraFor(LONG, ROOM, VIEW)!.zoom);
    expectInside(LONG, camera, other, ROOM.clear[0]!);
  });

  it.each([
    [90, 0],
    [-35, 0],
    [0, 60],
    [140, 45],
  ])("shows the whole line with the map turned %i and tilted %i degrees", (bearing, pitch) => {
    const view = { ...VIEW, bearing, pitch };
    const camera = cameraFor(LONG, ROOM, view)!;
    expect(camera.zoom).toBeGreaterThan(9);
    expectInside(LONG, camera, view, WHOLE);
  });

  it("goes over the legend when to leave it out would make the line too small", () => {
    const view = { ...VIEW, width: 320, height: 568 };
    const whole = { left: 8, top: 28, right: 312, bottom: 200 };
    const clear = [
      { ...whole, right: 112 },
      { ...whole, top: 198 },
    ];
    const wide = [-46.75, -23.6, -46.5, -23.59];
    const camera = cameraFor(wide, { clear, whole: [whole] }, view)!;
    expectInside(wide, camera, view, whole);
    expect(project([-46.5, -23.59], camera, view)[0]).toBeGreaterThan(112);
    const tall = [-46.6, -23.7, -46.59, -23.45];
    expectInside(tall, cameraFor(tall, { clear, whole: [whole] }, view)!, view, clear[0]!);
  });

  it("takes the place where the line gets larger", () => {
    const wide = { left: 8, top: 8, right: 836, bottom: 253 };
    const tall = { left: 352, top: 8, right: 836, bottom: 382 };
    const view = { ...VIEW, width: 844, height: 390 };
    const room = { clear: [], whole: [wide, tall] };
    const northSouth = [-46.6, -23.7, -46.59, -23.45];
    expectInside(northSouth, cameraFor(northSouth, room, view)!, view, tall);
    const eastWest = [-46.75, -23.6, -46.5, -23.59];
    expectInside(eastWest, cameraFor(eastWest, room, view)!, view, wide);
  });

  it("still finds a camera where the margin does not fit", () => {
    const whole = { left: 100, top: 100, right: 110, bottom: 110 };
    const camera = cameraFor(LONG, { clear: [], whole: [whole] }, VIEW)!;
    expectInside(LONG, camera, VIEW, whole);
  });

  it("gives no camera without points, or without room", () => {
    expect(cameraFor([], ROOM, VIEW)).toBeNull();
    expect(cameraFor(LONG, { clear: [], whole: [{ ...WHOLE, right: 300 }] }, VIEW)).toBeNull();
  });
});

describe("startLineView", () => {
  const start = (isLoaded: boolean) => {
    const trips = makeTrips([[[0, -46.6, -23.5]]]);
    const replay = { trips: isLoaded ? trips : undefined, onFrame: vi.fn() };
    const map = {
      on: vi.fn(),
      easeTo: vi.fn(),
      getContainer: () => ({ clientWidth: 1600, clientHeight: 900 }),
      getPadding: () => VIEW.padding,
      getBearing: () => 0,
      getPitch: () => 0,
      getVerticalFieldOfView: () => 36.87,
    };
    const show = startLineView(map as never, replay as never, {
      panelBox: () => ({ left: 16, top: 16, right: 352, bottom: 330 }),
      legend: {
        getBoundingClientRect: () => ({ left: 1384, top: 16, right: 1584, bottom: 176 }),
      } as never,
    });
    return {
      show,
      moves: map.easeTo,
      frame: () => replay.onFrame.mock.calls[0]![0](),
      load: () => (replay.trips = trips),
      fire: (type: string, originalEvent?: object) =>
        map.on.mock.calls.find(([name]) => name === type)![1]({ originalEvent }),
    };
  };

  it("moves once for each choice", () => {
    const { show, moves, frame } = start(true);
    frame();
    expect(moves).not.toHaveBeenCalled();
    show([0]);
    frame();
    frame();
    expect(moves).toHaveBeenCalledTimes(1);
    show([0]);
    frame();
    expect(moves).toHaveBeenCalledTimes(2);
  });

  it("does not move to a line that does not run in the hour", () => {
    const { show, moves, frame } = start(true);
    show([3]);
    frame();
    expect(moves).not.toHaveBeenCalled();
  });

  it("waits for the hour", () => {
    const { show, moves, frame, load, fire } = start(false);
    show([0]);
    frame();
    // The page itself, as when the phone turns.
    fire("movestart");
    expect(moves).not.toHaveBeenCalled();
    load();
    frame();
    frame();
    expect(moves).toHaveBeenCalledTimes(1);
  });

  it.each(["movestart", "wheel"])("no longer waits after a %s of the person", (type) => {
    const { show, moves, frame, load, fire } = start(false);
    show([0]);
    fire(type, {});
    load();
    frame();
    expect(moves).not.toHaveBeenCalled();
  });

  it("no longer waits if the line is cleared", () => {
    const { show, moves, frame, load } = start(false);
    show([0]);
    show(null);
    load();
    frame();
    expect(moves).not.toHaveBeenCalled();
  });
});
