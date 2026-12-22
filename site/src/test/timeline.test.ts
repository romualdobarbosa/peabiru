import { describe, expect, it } from "vitest";
import { readTimeline, segmentAt, startTime } from "../replay/timeline";

const hourFile = (hour: number, ...parts: [number, number][]) => ({
  file: `trips-${hour}.bin.gz`,
  hour,
  intervals: parts.map(([start_secs, end_secs]) => ({ start_secs, end_secs })),
});

const BASE = {
  time_zone: "America/Sao_Paulo",
  bounds: { west: -46.85, south: -24.03, east: -46.34, north: -23.33 },
};

/** The sample: from 13:14:09 to 15:14:00. */
const SAMPLE = {
  ...BASE,
  time_origin: "2026-12-18T16:14:09Z",
  files: [
    hourFile(13, [0, 2751]),
    hourFile(14, [2751, 6351]),
    hourFile(15, [6351, 7191]),
    { file: "routes.json" },
  ],
};

/** From 17:05 to 17:05 of the next day, in the order of the manifest: by hour of the day. */
const FULL_DAY = {
  ...BASE,
  time_origin: "2026-12-21T20:05:00Z",
  files: Array.from({ length: 24 }, (_, hour) => {
    if (hour === 17) return hourFile(17, [0, 3300], [86_100, 86_400]);
    const start = 3300 + ((hour + 24 - 18) % 24) * 3600;
    return hourFile(hour, [start, start + 3600]);
  }),
};

describe("readTimeline", () => {
  it("lists the parts of the hours in the order they play", () => {
    const { segments, end } = readTimeline(SAMPLE);
    expect(segments.map(({ hour, start }) => [hour, start])).toEqual([
      [13, 0],
      [14, 2751],
      [15, 6351],
    ]);
    expect(end).toBe(7191);
  });

  it("plays the hour in which a full day began twice, from the same file", () => {
    const { segments, end } = readTimeline(FULL_DAY);
    expect(segments).toHaveLength(25);
    expect(segments[0]).toMatchObject({ hour: 17, start: 0, end: 3300 });
    expect(segments[24]).toMatchObject({ hour: 17, start: 86_100, end: 86_400 });
    expect(segments[0]!.file).toBe(segments[24]!.file);
    expect(segments.map((s) => s.hour).slice(1, 9)).toEqual([18, 19, 20, 21, 22, 23, 0, 1]);
    expect(end).toBe(86_400);
  });

  it("refuses a manifest without hours or with a hole between them", () => {
    expect(() => readTimeline({ ...SAMPLE, files: [] })).toThrow(/no hours/);
    const files = [hourFile(13, [0, 2751]), hourFile(15, [6351, 7191])];
    expect(() => readTimeline({ ...SAMPLE, files })).toThrow(/2751/);
  });
});

describe("segmentAt", () => {
  it("does not include the end of a part", () => {
    const { segments } = readTimeline(SAMPLE);
    expect(segmentAt(segments, 0)).toBe(0);
    expect(segmentAt(segments, 2750.99)).toBe(0);
    expect(segmentAt(segments, 2751)).toBe(1);
    expect(segmentAt(segments, 7190.99)).toBe(2);
  });
});

describe("startTime", () => {
  // 17:30:00 UTC is 14:30:00 in São Paulo, whatever the zone of the browser.
  it("is the time of day of the visitor, in São Paulo", () => {
    const at = (iso: string) => startTime(SAMPLE, new Date(iso));
    expect(at("2027-03-02T17:30:00Z")).toBe(4551);
    expect(at("2027-03-02T16:14:09Z")).toBe(0);
    expect(at("2027-03-02T18:13:59Z")).toBe(7190);
  });

  it("is the beginning when the run does not have that time of day", () => {
    expect(startTime(SAMPLE, new Date("2027-03-02T18:14:00Z"))).toBe(0);
    expect(startTime(SAMPLE, new Date("2027-03-02T03:00:00Z"))).toBe(0);
  });

  it("finds any time of day in a full day, on the right side of the turn", () => {
    const at = (iso: string) => startTime(FULL_DAY, new Date(iso));
    expect(at("2027-03-02T20:05:00Z")).toBe(0);
    expect(at("2027-03-02T20:04:59Z")).toBe(86_399);
    expect(at("2027-03-02T03:00:00Z")).toBe(3300 + 6 * 3600);
  });
});
