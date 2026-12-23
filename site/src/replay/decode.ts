/**
 * Opens `trips-HH.bin.gz`. The format is described in the docstring of
 * `src/peabiru/replay/binary.py`, which is the source of truth.
 */

import { trailColorsOf } from "./color";
import { headingsOf } from "./headings";
import { type Slices, sliceTrails } from "./slices";
import { measureTrips } from "./speed";

const MAGIC = "PBTR";
const VERSION = 1;
const HEADER_BYTES = 20;
const MAX_STEP = 65_535;
/** Bit of a point at an end of the line. */
export const AT_TERMINAL = 1;
/** Bit of a point that comes after a jump. */
export const TRAIL_BREAK = 2;

/** The box of the coordinates in degrees, from `manifest.json`. */
export interface Bounds {
  west: number;
  south: number;
  east: number;
  north: number;
}

/**
 * The trips of an hour, in the layout that the binary `data` of `TripsLayer` takes.
 *
 * A trip is a row of the file. A path is a stretch of a trip without a break in the
 * trail, so it is what the layer draws as a line. Each array has its own buffer.
 */
export interface HourTrips extends Slices {
  /** First point of each trip, and the number of points at the end. */
  tripStarts: Uint32Array<ArrayBuffer>;
  /** Position of the route of each trip in `routes.json`. */
  routes: Uint16Array<ArrayBuffer>;
  /** First point of each path, and the number of points at the end. */
  pathStarts: Uint32Array<ArrayBuffer>;
  /** The trip of each path. */
  pathTrips: Uint32Array<ArrayBuffer>;
  /** Longitude and latitude of each point, one after the other. */
  positions: Float32Array<ArrayBuffer>;
  /** Whole seconds of each point since `time_origin`. Two points can have the same. */
  seconds: Float32Array<ArrayBuffer>;
  /** Bits of each point. Bit 0: at an end of the line. Bit 1: the trail breaks before it. */
  flags: Uint8Array<ArrayBuffer>;
  /** Where the bus points to when it gets to each point, in degrees clockwise from north. */
  headings: Float32Array<ArrayBuffer>;
  /** Meters of the trip until each point that count for the speed. See `speed.ts`. */
  measuredM: Float32Array<ArrayBuffer>;
  /** The seconds that those meters took. */
  measuredSecs: Float32Array<ArrayBuffer>;
  /** RGBA of the stretch of the trail that begins at each point. */
  trailColors: Uint8Array<ArrayBuffer>;
}

/** Opens the gzip, unless the browser already did because of `Content-Encoding`. */
export async function gunzip(data: ArrayBuffer): Promise<ArrayBuffer> {
  const [first, second] = new Uint8Array(data);
  if (first !== 0x1f || second !== 0x8b) return data;
  const opened = new Blob([data]).stream().pipeThrough(new DecompressionStream("gzip"));
  try {
    return await new Response(opened).arrayBuffer();
  } catch (cause) {
    throw new Error("the gzip is damaged or cut short", { cause });
  }
}

/**
 * Decodes the content of the file, already out of the gzip.
 *
 * Throws if it is not version 1 of the format, or does not have the size it declares.
 *
 * @param cityKmh The speed of the city in that hour, which the trail colors compare with.
 */
export function decodeTrips(
  raw: ArrayBuffer,
  bounds: Bounds,
  cityKmh: number | null = null,
): HourTrips {
  const { tripCount, pointCount, gapCount } = readHeader(raw);

  // The columns are aligned, so each one opens in place. They are little-endian, as is
  // every machine that runs a browser today.
  let offset = HEADER_BYTES;
  const take = (bytes: number): number => {
    const begin = offset;
    offset += bytes;
    return begin;
  };
  const uint32 = (count: number) => new Uint32Array(raw, take(count * 4), count);
  const uint16 = (count: number) => new Uint16Array(raw, take(count * 2), count);
  const starts = uint32(tripCount + 1);
  const firstSeconds = uint32(tripCount);
  const longGapPoints = uint32(gapCount);
  const longGapSeconds = uint32(gapCount);
  const firstX = uint16(tripCount);
  const firstY = uint16(tripCount);
  const routes = uint16(tripCount);
  const dSeconds = uint16(pointCount);
  // Read without a sign: the sum is modulo 65536, so the result is the same.
  const dX = uint16(pointCount);
  const dY = uint16(pointCount);
  const flags = new Uint8Array(raw, take(pointCount), pointCount);
  checkStarts(starts, pointCount);

  const positions = new Float32Array(pointCount * 2);
  const seconds = new Float32Array(pointCount);
  longGapPoints.forEach((point, i) => {
    seconds[point] = longGapSeconds[i]!;
  });
  const xStep = (bounds.east - bounds.west) / MAX_STEP;
  const yStep = (bounds.north - bounds.south) / MAX_STEP;
  const pathStarts: number[] = [];
  const pathTrips: number[] = [];

  for (let trip = 0; trip < tripCount; trip++) {
    const begin = starts[trip]!;
    const end = starts[trip + 1]!;
    let time = firstSeconds[trip]!;
    let x = firstX[trip]!;
    let y = firstY[trip]!;
    for (let i = begin; i < end; i++) {
      time += dSeconds[i]! + seconds[i]!;
      x = (x + dX[i]!) & 0xffff;
      y = (y + dY[i]!) & 0xffff;
      seconds[i] = time;
      positions[i * 2] = bounds.west + x * xStep;
      positions[i * 2 + 1] = bounds.south + y * yStep;
      if (i === begin || flags[i]! & TRAIL_BREAK) {
        pathStarts.push(i);
        pathTrips.push(trip);
      }
    }
  }
  pathStarts.push(pointCount);

  const trips = {
    // Copies of the small columns, so that they do not keep the whole file in memory.
    tripStarts: starts.slice(),
    routes: routes.slice(),
    flags: flags.slice(),
    pathStarts: Uint32Array.from(pathStarts),
    pathTrips: Uint32Array.from(pathTrips),
    positions,
    seconds,
  };
  const measured = { ...trips, ...measureTrips(trips) };
  return {
    ...measured,
    headings: headingsOf(trips),
    trailColors: trailColorsOf(measured, cityKmh),
    ...sliceTrails(trips),
  };
}

function readHeader(raw: ArrayBuffer) {
  const magic = String.fromCharCode(...new Uint8Array(raw, 0, Math.min(4, raw.byteLength)));
  if (magic !== MAGIC) throw new Error("this is not a trips file");
  if (raw.byteLength < HEADER_BYTES) {
    throw new Error(`the header has ${raw.byteLength} bytes, not ${HEADER_BYTES}`);
  }
  const header = new DataView(raw);
  const version = header.getUint16(4, true);
  if (version !== VERSION) {
    throw new Error(`the trips file is version ${version}, and this site reads ${VERSION}`);
  }
  const headerBytes = header.getUint16(6, true);
  if (headerBytes !== HEADER_BYTES) {
    throw new Error(`the header says it has ${headerBytes} bytes, not ${HEADER_BYTES}`);
  }
  const tripCount = header.getUint32(8, true);
  const pointCount = header.getUint32(12, true);
  const gapCount = header.getUint32(16, true);
  // Per trip 4 + 4 + 2 + 2 + 2, per long gap 4 + 4, per point 2 + 2 + 2 + 1.
  const size = HEADER_BYTES + 4 + tripCount * 14 + gapCount * 8 + pointCount * 7;
  if (raw.byteLength !== size) {
    throw new Error(`the trips file has ${raw.byteLength} bytes, not ${size}`);
  }
  return { tripCount, pointCount, gapCount };
}

function checkStarts(starts: Uint32Array, pointCount: number): void {
  const isInOrder = starts.every((start, i) => (i === 0 ? start === 0 : start > starts[i - 1]!));
  if (!isInOrder || starts.at(-1) !== pointCount) {
    throw new Error("the trip starts do not cover the points in order");
  }
}
