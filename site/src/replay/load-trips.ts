import type { Bounds, HourTrips } from "./decode";
import type { TripsReply, TripsRequest } from "./worker";

/**
 * Downloads and decodes `trips-HH.bin.gz` in a worker of its own, which ends with it.
 *
 * Rejects if the download fails, the file is not right or the worker does not run.
 */
export function loadTrips(url: string, bounds: Bounds): Promise<HourTrips> {
  const worker = new Worker(new URL("./worker.ts", import.meta.url), { type: "module" });
  return new Promise<HourTrips>((resolve, reject) => {
    worker.addEventListener("message", ({ data }: MessageEvent<TripsReply>) => {
      if ("trips" in data) resolve(data.trips);
      else reject(new Error(data.error));
    });
    worker.addEventListener("error", (event) => {
      reject(new Error(`${url}: the worker failed: ${event.message || "it did not load"}`));
    });
    const request: TripsRequest = { url: new URL(url, location.href).href, bounds };
    worker.postMessage(request);
  }).finally(() => worker.terminate());
}
