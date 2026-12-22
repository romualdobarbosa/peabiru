import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";
import { loadTrips } from "../replay/load-trips";
import expected from "./fixtures/trips-17.expected.json";
import exampleUrl from "./fixtures/trips-17.bin.gz?url&inline";

const PAGE = "https://example.test/como-funciona/";
const terminate = vi.fn();
let workerIsBroken = false;

/** Runs the real worker.ts in this thread, with the messages cloned as in a browser. */
class InlineWorker extends EventTarget {
  readonly #scope = new EventTarget();
  readonly #ready: Promise<unknown>;
  terminate = terminate;

  constructor() {
    super();
    vi.stubGlobal(
      "self",
      Object.assign(this.#scope, {
        postMessage: (message: unknown, options?: StructuredSerializeOptions) =>
          this.dispatchEvent(
            new MessageEvent("message", { data: structuredClone(message, options) }),
          ),
      }),
    );
    vi.resetModules();
    this.#ready = import("../replay/worker");
  }

  async postMessage(message: unknown): Promise<void> {
    await this.#ready;
    if (workerIsBroken) this.dispatchEvent(new Event("error"));
    else this.#scope.dispatchEvent(new MessageEvent("message", { data: structuredClone(message) }));
  }
}

const realFetch = globalThis.fetch;
const respond = (make: () => Promise<Response>) => {
  const fake = vi.fn((_url: string) => make());
  vi.stubGlobal("fetch", fake);
  return fake;
};

beforeEach(() => {
  workerIsBroken = false;
  terminate.mockClear();
  vi.stubGlobal("Worker", InlineWorker);
  vi.stubGlobal("location", new URL(PAGE));
});
afterEach(() => vi.unstubAllGlobals());

describe("loadTrips", () => {
  it("downloads and decodes an hour, and ends the worker", async () => {
    const fake = respond(() => realFetch(exampleUrl));
    const trips = await loadTrips("../data/run/trips-17.bin.gz", expected.bounds);
    // The worker would resolve a relative address from its own file.
    expect(fake).toHaveBeenCalledWith("https://example.test/data/run/trips-17.bin.gz");
    expect([...trips.routes]).toEqual(expected.trips.map((trip) => trip.route_index));
    expect(trips.positions).toBeInstanceOf(Float32Array);
    expect(terminate).toHaveBeenCalledOnce();
  });

  it.each([
    ["an HTTP error", async () => new Response("", { status: 404 }), /trips-17.*HTTP 404/],
    ["a network error", () => Promise.reject(new TypeError("no network")), /trips-17.*no network/],
    ["a page in place of the file", async () => new Response("<html>"), /trips-17.*not a trips/],
  ])("rejects on %s", async (_, make, message) => {
    respond(make);
    await expect(loadTrips("/trips-17.bin.gz", expected.bounds)).rejects.toThrow(message);
    expect(terminate).toHaveBeenCalledOnce();
  });

  it("ends the worker, and the download with it, when it is aborted", async () => {
    respond(() => new Promise(() => {}));
    const controller = new AbortController();
    const loading = loadTrips("/trips-17.bin.gz", expected.bounds, controller.signal);
    controller.abort();
    await expect(loading).rejects.toThrow(/abort/i);
    expect(terminate).toHaveBeenCalledOnce();
  });

  it("rejects when the worker itself does not run", async () => {
    workerIsBroken = true;
    await expect(loadTrips("/trips-17.bin.gz", expected.bounds)).rejects.toThrow(/worker/);
    expect(terminate).toHaveBeenCalledOnce();
  });
});
