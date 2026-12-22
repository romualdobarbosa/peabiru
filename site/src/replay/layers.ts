import type { Color, Layer } from "@deck.gl/core";
import { TripsLayer } from "@deck.gl/geo-layers";
import { IconLayer, ScatterplotLayer } from "@deck.gl/layers";
import type { BusFrame } from "./buses";
import { FADE_IN_ZOOM, NEIGHBORHOOD_ZOOM, TRAIL_SECONDS, type Trails, trailOpacity } from "./trails";

const HALO: Color = [11, 18, 32, 230];
const DOT_RADIUS_PX = 2;
/** Where the trails come in, the dots have an outline and grow, to stand out of them. */
const NEAR_DOT_RADIUS_PX = 2.5;
const DOT_OUTLINE: Color = [11, 18, 32, 220];

// The bus, in pixels of the screen, with a margin around it so that its edge is smooth.
const BUS_WIDTH = 6;
const BUS_LENGTH = 14;
const BUS_MARGIN = 2;
const HALO_GROWTH = 3;
/** Pixels of the drawing in a pixel of the screen. */
const BUS_SCALE = 6;
const ICON_WIDTH = (BUS_WIDTH + 2 * BUS_MARGIN) * BUS_SCALE;
const ICON_HEIGHT = (BUS_LENGTH + 2 * BUS_MARGIN) * BUS_SCALE;

/** How buses and trails are drawn. */
export interface Look {
  opacity: number;
  /** Times the size of the bus in the neighborhood view. */
  busScale: number;
  /** Pixels more in the radius of the dots. */
  dotGrowth: number;
  trailWidth: number;
}

export const PLAIN: Look = { opacity: 1, busScale: 1, dotGrowth: 0, trailWidth: 1 };
/** All the buses, while a line is chosen: only a background. */
export const DIM: Look = { ...PLAIN, opacity: 0.04 };
/** The buses of the chosen line, drawn again over the others. */
export const LIT: Look = { opacity: 1, busScale: 1.35, dotGrowth: 2, trailWidth: 2 };

/** All flat on the map, in the order of the list. */
const FLAT = { depthCompare: "always", depthWriteEnabled: false } as const;

/**
 * Prepares trails for `trailLayer`. Do it once for each `Trails`: with a new object at
 * each frame, everything would go to the GPU again.
 */
export function trailData({ pathStarts, positions, seconds, trailColors }: Trails) {
  return {
    length: pathStarts.length - 1,
    startIndices: pathStarts,
    attributes: {
      getPath: { value: positions, size: 2 },
      getTimestamps: { value: seconds, size: 1 },
      getColor: { value: trailColors, size: 4, normalized: true },
    },
  };
}

/** A hidden layer keeps its data on the GPU, ready to appear. */
export function trailLayer(
  id: string,
  data: ReturnType<typeof trailData>,
  time: number,
  zoom: number,
  isVisible: boolean,
  beforeId: string,
  look = PLAIN,
): Layer {
  const opacity = trailOpacity(zoom);
  return new TripsLayer({
    id: `trails-${id}`,
    // MapLibreOverlay reads it, and the types of the layer do not have it.
    ...{ beforeId },
    data,
    // Without this, deck.gl would copy each path to see if it is closed.
    _pathType: "open",
    visible: isVisible && opacity > 0,
    opacity: opacity * look.opacity,
    currentTime: time,
    trailLength: TRAIL_SECONDS,
    getWidth: look.trailWidth,
    widthUnits: "pixels",
    capRounded: true,
    jointRounded: true,
    parameters: FLAT,
  });
}

/**
 * The buses: dots in the city view, and in the neighborhood view a shape with a front.
 *
 * @param id Each frame needs its own, and has always the same size.
 */
export function busLayers(id: string, buses: BusFrame, zoom: number, look = PLAIN): Layer[] {
  const { count } = buses;
  const getPosition = { value: buses.positions.subarray(0, count * 2), size: 2 };
  const colors = { value: buses.colors.subarray(0, count * 4), size: 4, normalized: true };
  if (zoom < NEIGHBORHOOD_ZOOM) {
    const isNear = zoom >= FADE_IN_ZOOM;
    const isOutlined = isNear || look.dotGrowth > 0;
    return [
      new ScatterplotLayer({
        id: `${id}-dots`,
        data: { length: count, attributes: { getPosition, getFillColor: colors } },
        getRadius: (isNear ? NEAR_DOT_RADIUS_PX : DOT_RADIUS_PX) + look.dotGrowth,
        // Without it, a new radius would not go to the GPU.
        updateTriggers: { getRadius: isNear },
        radiusUnits: "pixels",
        stroked: isOutlined,
        getLineColor: DOT_OUTLINE,
        getLineWidth: 1,
        lineWidthUnits: "pixels",
        opacity: look.opacity,
        parameters: FLAT,
      }),
    ];
  }

  const shape = {
    data: {
      length: count,
      attributes: {
        getPosition,
        getAngle: { value: anglesOf(buses), size: 1 },
        instanceIconDefs: iconDefs(count),
      },
    },
    // It takes a canvas too, which the types leave out. A URL would load again, and the
    // buses blink, each time the zoom comes to this view.
    iconAtlas: busIcon() as unknown as string,
    iconMapping: {},
    sizeUnits: "pixels",
    // Lies on the map, so that it turns with it.
    billboard: false,
    opacity: look.opacity,
    parameters: FLAT,
  } as const;
  return [
    new IconLayer({
      ...shape,
      id: `${id}-halo`,
      getSize: (BUS_LENGTH + 2 * BUS_MARGIN) * look.busScale + HALO_GROWTH,
      getColor: HALO,
    }),
    new IconLayer({
      ...shape,
      id,
      data: {
        length: count,
        attributes: { ...shape.data.attributes, getColor: colors },
      },
      getSize: (BUS_LENGTH + 2 * BUS_MARGIN) * look.busScale,
    }),
  ];
}

/** One for each frame, because deck.gl reads them only when it draws. */
const anglesOfFrame = new WeakMap<BusFrame, Float32Array>();

/** deck.gl turns the icons counterclockwise. */
function anglesOf(buses: BusFrame): Float32Array {
  const { headings, count } = buses;
  let angles = anglesOfFrame.get(buses);
  if (!angles || angles.length < count) {
    anglesOfFrame.set(buses, (angles = new Float32Array(headings.length)));
  }
  for (let bus = 0; bus < count; bus++) angles[bus] = -headings[bus]!;
  return angles.subarray(0, count);
}

let defs: { value: Float32Array; size: number } = { value: new Float32Array(0), size: 7 };

/**
 * What `IconLayer` would find for each bus from `getIcon`, already in its own layout.
 * It is the same icon for all, so this goes to the GPU only when it has to grow.
 */
function iconDefs(count: number) {
  if (defs.value.length < count * 7) {
    // Offset x and y, then x, y, width and height in the atlas, and 1 to color it.
    const icon = [0, 0, 0, 0, ICON_WIDTH, ICON_HEIGHT, 1];
    const value = Float32Array.from({ length: count * 2 * 7 }, (_, i) => icon[i % 7]!);
    defs = { value, size: 7 };
  }
  return defs;
}

let icon: HTMLCanvasElement | undefined;

/** Draws the bus once: a rectangle with a pointed front, headed north. */
function busIcon(): HTMLCanvasElement {
  if (icon) return icon;
  icon = document.createElement("canvas");
  icon.width = ICON_WIDTH;
  icon.height = ICON_HEIGHT;
  const pen = icon.getContext("2d")!;
  pen.scale(BUS_SCALE, BUS_SCALE);
  pen.translate(BUS_MARGIN, BUS_MARGIN);
  const shoulder = BUS_WIDTH * 0.55;
  const corner = 1.2;
  pen.moveTo(BUS_WIDTH / 2, 0);
  pen.lineTo(BUS_WIDTH, shoulder);
  pen.arcTo(BUS_WIDTH, BUS_LENGTH, 0, BUS_LENGTH, corner);
  pen.arcTo(0, BUS_LENGTH, 0, shoulder, corner);
  pen.lineTo(0, shoulder);
  pen.closePath();
  pen.fillStyle = "#fff";
  pen.fill();
  return icon;
}
