import type { Bounds, HourTrips } from "./decode";
import type { TripsReply, TripsRequest } from "./worker";

/**
 * Downloads and decodes `trips-HH.bin.gz` in a worker of its own, which ends with it.
 *
 * `cityKmh` is the speed of the city in that hour, for the colors of the trails.
 *
 * Rejects if the download fails, the file is not right or the worker does not run. Also
 * if the signal is aborted, which ends the worker and its download.
 */
export function loadTrips(
  url: string,
  bounds: Bounds,
  cityKmh: number | null,
  signal?: AbortSignal,
): Promise<HourTrips> {
  const worker = new Worker(new URL("./worker.ts", import.meta.url), { type: "module" });
  return new Promise<HourTrips>((resolve, reject) => {
    signal?.addEventListener("abort", () => reject(signal.reason), { once: true });
    worker.addEventListener("message", ({ data }: MessageEvent<TripsReply>) => {
      if ("trips" in data) resolve(data.trips);
      else reject(new Error(data.error));
    });
    worker.addEventListener("error", (event) => {
      reject(new Error(`${url}: the worker failed: ${event.message || "it did not load"}`));
    });
    const request: TripsRequest = { url: new URL(url, location.href).href, bounds, cityKmh };
    worker.postMessage(request);
  }).finally(() => worker.terminate());
}
