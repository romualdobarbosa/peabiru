import { describe, expect, it } from "vitest";
import { type Bounds, decodeTrips, gunzip, type HourTrips } from "../replay/decode";
import expected from "./fixtures/trips-17.expected.json";
import exampleUrl from "./fixtures/trips-17.bin.gz?url&inline";

// Half a step of the 16 bits, plus half a step of Float32 at that magnitude.
const LON_ERROR = (expected.bounds.east - expected.bounds.west) / 65535 / 2 + 2 ** -19;
const LAT_ERROR = (expected.bounds.north - expected.bounds.south) / 65535 / 2 + 2 ** -20;

const POINTS = expected.trips.reduce((total, trip) => total + trip.seconds.length, 0);

async function readExample(): Promise<ArrayBuffer> {
  return (await fetch(exampleUrl)).arrayBuffer();
}

async function openExample(): Promise<ArrayBuffer> {
  return gunzip(await readExample());
}

function pointsOf(trips: HourTrips, trip: number) {
  const [begin, end] = [trips.tripStarts[trip], trips.tripStarts[trip + 1]];
  const positions = [...trips.positions.subarray(begin! * 2, end! * 2)];
  return {
    seconds: [...trips.seconds.subarray(begin, end)],
    lons: positions.filter((_, i) => i % 2 === 0),
    lats: positions.filter((_, i) => i % 2 === 1),
    flags: [...trips.flags.subarray(begin, end)],
  };
}

function expectClose(found: number[], wanted: number[], error: number): void {
  expect(found).toHaveLength(wanted.length);
  found.forEach((value, i) => expect(Math.abs(value - wanted[i]!)).toBeLessThanOrEqual(error));
}

describe("decodeTrips", () => {
  it("finds the points that Python wrote", async () => {
    const trips = decodeTrips(await openExample(), expected.bounds);

    expect([...trips.routes]).toEqual(expected.trips.map((trip) => trip.route_index));
    expect(trips.tripStarts).toHaveLength(expected.trips.length + 1);
    expected.trips.forEach((wanted, i) => {
      const found = pointsOf(trips, i);
      expect(found.seconds).toEqual(wanted.seconds);
      expect(found.flags).toEqual(wanted.flags);
      expectClose(found.lons, wanted.lons, LON_ERROR);
      expectClose(found.lats, wanted.lats, LAT_ERROR);
    });
  });

  it("starts a new path where the trail breaks", async () => {
    const trips = decodeTrips(await openExample(), expected.bounds);
    // Only the fifth trip jumps, at its second point, which is point 17.
    expect([...trips.tripStarts]).toEqual([0, 5, 11, 14, 16, 19, 23]);
    expect([...trips.pathStarts]).toEqual([0, 5, 11, 14, 16, 17, 19, 23]);
    expect([...trips.pathTrips]).toEqual([0, 1, 2, 3, 4, 4, 5]);
  });

  it("ignores the break bit in the first point of a trip", async () => {
    const raw = await openExample();
    const flags = new Uint8Array(raw, raw.byteLength - POINTS);
    flags[0] = 2;
    flags[5] = 3;
    const trips = decodeTrips(raw, expected.bounds);
    expect([...trips.pathStarts]).toEqual([0, 5, 11, 14, 16, 17, 19, 23]);
    expect(trips.flags[5]).toBe(3);
  });

  it("gives each array its own buffer, so all can be transferred", async () => {
    const trips = decodeTrips(await openExample(), expected.bounds);
    const buffers = Object.values(trips).map((array) => array.buffer);
    expect(new Set(buffers).size).toBe(buffers.length);
    expect(() => structuredClone(trips, { transfer: buffers })).not.toThrow();
    expect(trips.positions).toHaveLength(0);
  });

  it("accepts a file without trips", () => {
    const raw = new ArrayBuffer(24);
    new Uint8Array(raw).set([0x50, 0x42, 0x54, 0x52, 1, 0, 20, 0]);
    const trips = decodeTrips(raw, expected.bounds);
    expect(trips.routes).toHaveLength(0);
    expect([...trips.pathStarts]).toEqual([0]);
  });
});

describe("a file that is not right", () => {
  const change = async (offset: number, value: number, bounds: Bounds = expected.bounds) => {
    const raw = await openExample();
    new DataView(raw).setUint16(offset, value, true);
    return () => decodeTrips(raw, bounds);
  };

  it("refuses another magic", async () => {
    expect(await change(0, 0)).toThrow(/not a trips file/);
    const page = new TextEncoder().encode("<!doctype html><title>404</title>");
    expect(() => decodeTrips(page.buffer, expected.bounds)).toThrow(/not a trips file/);
    expect(() => decodeTrips(new ArrayBuffer(0), expected.bounds)).toThrow(/not a trips file/);
  });

  it("refuses another version", async () => {
    expect(await change(4, 2)).toThrow(/version 2/);
  });

  it("refuses another header size", async () => {
    expect(await change(6, 24)).toThrow(/header/);
  });

  it("refuses a file cut anywhere, or with bytes left", async () => {
    const raw = await openExample();
    for (let size = 4; size < raw.byteLength; size++) {
      expect(() => decodeTrips(raw.slice(0, size), expected.bounds)).toThrow(/bytes/);
    }
    const longer = new Uint8Array(raw.byteLength + 1);
    longer.set(new Uint8Array(raw));
    expect(() => decodeTrips(longer.buffer, expected.bounds)).toThrow(/bytes/);
  });

  it("refuses trips that do not cover the points in order", async () => {
    expect(await change(20, 1)).toThrow(/trip starts/);
    expect(await change(24, 11)).toThrow(/trip starts/);
    expect(await change(44, 22)).toThrow(/trip starts/);
  });
});

describe("gunzip", () => {
  it("returns the same buffer when the browser has already opened it", async () => {
    const raw = await openExample();
    expect(await gunzip(raw)).toBe(raw);
  });

  it("refuses a gzip cut short", async () => {
    const data = await readExample();
    await expect(gunzip(data.slice(0, -20))).rejects.toThrow(/gzip/);
  });
});
