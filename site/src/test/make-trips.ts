import type { HourTrips } from "../replay/decode";
import { trailColorsOf } from "../replay/color";
import { headingsOf } from "../replay/headings";
import { sliceTrails } from "../replay/slices";
import { measureTrips } from "../replay/speed";

/** A point: second, longitude, latitude and, if it has any, the flags. */
export type Point = [second: number, lon: number, lat: number, flags?: number];

/** Builds the trips of an hour by hand, as `decodeTrips` returns them. */
export function makeTrips(rows: Point[][], cityKmh: number | null = null): HourTrips {
  const points = rows.flat();
  const tripStarts = [0];
  const pathStarts: number[] = [];
  const pathTrips: number[] = [];
  rows.forEach((row, trip) => {
    const begin = tripStarts[trip]!;
    row.forEach(([, , , flags = 0], i) => {
      if (i > 0 && !(flags & 2)) return;
      pathStarts.push(begin + i);
      pathTrips.push(trip);
    });
    tripStarts.push(begin + row.length);
  });
  const trips = {
    tripStarts: Uint32Array.from(tripStarts),
    routes: new Uint16Array(rows.length),
    pathStarts: Uint32Array.from([...pathStarts, points.length]),
    pathTrips: Uint32Array.from(pathTrips),
    positions: Float32Array.from(points.flatMap(([, lon, lat]) => [lon, lat])),
    seconds: Float32Array.from(points.map(([second]) => second)),
    flags: Uint8Array.from(points.map(([, , , flags = 0]) => flags)),
  };
  const measured = { ...trips, ...measureTrips(trips) };
  return {
    ...measured,
    headings: headingsOf(trips),
    trailColors: trailColorsOf(measured, cityKmh),
    ...sliceTrails(trips),
  };
}
