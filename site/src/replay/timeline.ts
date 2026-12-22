import type { Bounds } from "./decode";

export const DAY_SECONDS = 86_400;

/** What the replay reads of `manifest.json`, which `peabiru export-replay` writes. */
export interface Manifest {
  time_zone: string;
  /** Second zero of the run, in UTC. */
  time_origin: string;
  bounds: Bounds;
  /** Only the hours have `hour` and `intervals`. */
  files: {
    file: string;
    hour?: number;
    intervals?: { start_secs: number; end_secs: number }[];
  }[];
}

/**
 * A part of the run that plays from one file, in seconds since `time_origin`. The end is
 * not included. A run of 24 h has the hour in which it began twice, first and last, both
 * from the same file.
 */
export interface Segment {
  /** Hour of the day in São Paulo, from 0 to 23. */
  hour: number;
  file: string;
  start: number;
  end: number;
}

/** Returns the parts in the order they play, and the second in which the run ends. */
export function readTimeline(manifest: Manifest): { segments: Segment[]; end: number } {
  const segments = manifest.files
    .flatMap(({ file, hour, intervals }) =>
      hour === undefined || !intervals
        ? []
        : intervals.map(({ start_secs: start, end_secs: end }) => ({ hour, file, start, end })),
    )
    .sort((a, b) => a.start - b.start);
  if (!segments.length) throw new Error("the manifest has no hours");
  let end = 0;
  for (const segment of segments) {
    if (segment.start !== end) throw new Error(`the manifest has no hour at second ${end}`);
    end = segment.end;
  }
  return { segments, end };
}

/** Returns the index of the part that has a second of the run. */
export function segmentAt(segments: Segment[], time: number): number {
  return segments.findLastIndex((segment) => segment.start <= time);
}

/**
 * Returns the second of the run at the time of day that it is now in São Paulo.
 *
 * A run shorter than a day may not have it. Then it is the beginning of the run.
 */
export function startTime(manifest: Manifest, now: Date): number {
  const { end } = readTimeline(manifest);
  const origin = secondOfDay(new Date(manifest.time_origin), manifest.time_zone);
  const time = (secondOfDay(now, manifest.time_zone) - origin + DAY_SECONDS) % DAY_SECONDS;
  return time < end ? time : 0;
}

/** Returns the seconds since 0h that a clock shows in a time zone. */
export function secondOfDay(moment: Date, timeZone: string): number {
  const text = new Intl.DateTimeFormat("en-GB", {
    timeZone,
    hourCycle: "h23",
    hour: "2-digit",
    minute: "2-digit",
    second: "2-digit",
  }).format(moment);
  const [hour, minute, second] = text.split(":").map(Number);
  return hour! * 3600 + minute! * 60 + second!;
}
