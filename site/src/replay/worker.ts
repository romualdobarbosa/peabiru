/** Downloads and decodes one hour outside the main thread. `load-trips.ts` talks to it. */

import { type Bounds, decodeTrips, gunzip, type HourTrips } from "./decode";

export interface TripsRequest {
  /** Absolute, because here a relative one would start from the file of the worker. */
  url: string;
  bounds: Bounds;
  /** The speed of the city in that hour. */
  cityKmh: number | null;
}

export type TripsReply = { trips: HourTrips } | { error: string };

async function load({ url, bounds, cityKmh }: TripsRequest): Promise<HourTrips> {
  const response = await fetch(url);
  if (!response.ok) throw new Error(`HTTP ${response.status}`);
  return decodeTrips(await gunzip(await response.arrayBuffer()), bounds, cityKmh);
}

self.addEventListener("message", async ({ data }: MessageEvent<TripsRequest>) => {
  try {
    const trips = await load(data);
    const transfer = Object.values(trips).map((array) => array.buffer);
    self.postMessage({ trips } satisfies TripsReply, { transfer });
  } catch (error) {
    const reason = error instanceof Error ? error.message : String(error);
    self.postMessage({ error: `${data.url}: ${reason}` } satisfies TripsReply);
  }
});
