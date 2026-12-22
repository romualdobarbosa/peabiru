import { describe, expect, it, vi } from "vitest";
import type { HourTrips } from "../replay/decode";
import { HourStore } from "../replay/hours";
import { makeTrips } from "./make-trips";

const settle = () => new Promise((resolve) => setTimeout(resolve));

/** A store whose downloads end when the test says so. */
function setUp() {
  const calls: { file: string; signal: AbortSignal; done: (t: HourTrips) => void; fail: () => void }[] = [];
  const store = new HourStore(
    (file, signal) =>
      new Promise((resolve, reject) => {
        calls.push({ file, signal, done: resolve, fail: () => reject(new Error(`${file}: no`)) });
      }),
  );
  return { store, calls, files: () => calls.map((call) => call.file) };
}

describe("HourStore", () => {
  it("downloads the current hour first, and the next one after it", async () => {
    const { store, calls, files } = setUp();
    store.want(["13", "14"], 0);
    store.want(["13", "14"], 16);
    expect(files()).toEqual(["13"]);
    expect(store.state("13")).toBe("loading");
    const trips = makeTrips([]);
    calls[0]!.done(trips);
    await settle();
    expect(store.state("13")).toBe("ready");
    expect(store.get("13")).toBe(trips);
    store.want(["13", "14"], 32);
    expect(files()).toEqual(["13", "14"]);
  });

  it("keeps the hour that was next, and drops the one that passed", async () => {
    const { store, calls, files } = setUp();
    store.want(["13"], 0);
    calls[0]!.done(makeTrips([]));
    await settle();
    store.want(["13", "14"], 0);
    calls[1]!.done(makeTrips([]));
    await settle();
    store.want(["14", "15"], 0);
    expect(store.get("13")).toBeUndefined();
    expect(store.state("14")).toBe("ready");
    expect(files()).toEqual(["13", "14", "15"]);
  });

  it("cancels a download that is no longer wanted, and ignores its answer", async () => {
    const { store, calls } = setUp();
    store.want(["13", "14"], 0);
    store.want(["20", "21"], 0);
    expect(calls[0]!.signal.aborted).toBe(true);
    calls[0]!.done(makeTrips([]));
    await settle();
    expect(store.get("13")).toBeUndefined();
    // Back to it: the old answer does not count for the new download either.
    store.want(["13", "14"], 0);
    expect(store.state("13")).toBe("loading");
    expect(calls).toHaveLength(3);
  });

  it("tries again after a failure, each time later, and tells it failed meanwhile", async () => {
    const warn = vi.spyOn(console, "warn").mockImplementation(() => {});
    const { store, calls, files } = setUp();
    store.want(["13", "14"], 0);
    calls[0]!.fail();
    await settle();
    expect(store.state("13")).toBe("failed");
    expect(warn).toHaveBeenCalledOnce();
    // A failure does not hold the next hour back.
    store.want(["13", "14"], 10);
    expect(files()).toEqual(["13", "14"]);
    store.want(["13", "14"], 3010);
    expect(files()).toEqual(["13", "14", "13"]);
    expect(store.state("13")).toBe("failed");
    calls[2]!.fail();
    await settle();
    store.want(["13", "14"], 3020);
    store.want(["13", "14"], 8000);
    expect(calls).toHaveLength(3);
    store.want(["13", "14"], 9020);
    calls[3]!.done(makeTrips([]));
    await settle();
    expect(store.state("13")).toBe("ready");
    warn.mockRestore();
  });

  it("downloads once a file that is both the current hour and the next", () => {
    const { store, files } = setUp();
    store.want(["17", "17"], 0);
    expect(files()).toEqual(["17"]);
  });
});
