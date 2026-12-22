import type { HourTrips } from "./decode";

const FIRST_RETRY_MS = 3_000;
const LAST_RETRY_MS = 30_000;

export type HourState = "loading" | "ready" | "failed";

interface Entry {
  state: HourState;
  trips?: HourTrips;
  /** Ends the download, if there is one. */
  download: AbortController | null;
  failures: number;
  retryAt: number;
}

/** Keeps in memory only the hours that the replay needs now. */
export class HourStore {
  readonly #load: (file: string, signal: AbortSignal) => Promise<HourTrips>;
  readonly #entries = new Map<string, Entry>();

  constructor(load: (file: string, signal: AbortSignal) => Promise<HourTrips>) {
    this.#load = load;
  }

  /** The state of a file. One that nobody asked for yet counts as loading. */
  state(file: string): HourState {
    return this.#entries.get(file)?.state ?? "loading";
  }

  get(file: string): HourTrips | undefined {
    return this.#entries.get(file)?.trips;
  }

  /**
   * Says which files are needed, the most urgent first. Call it at every frame.
   *
   * Each one is downloaded after the one before it. The others are dropped, and their
   * downloads cancelled. One that failed is tried again, later each time.
   */
  want(files: string[], nowMs: number): void {
    for (const [file, entry] of this.#entries) {
      if (files.includes(file)) continue;
      this.#entries.delete(file);
      entry.download?.abort();
    }
    for (const file of files) {
      const entry = this.#entries.get(file);
      if (!entry || (entry.state === "failed" && !entry.download && nowMs >= entry.retryAt)) {
        void this.#download(file, nowMs);
      }
      if (this.state(file) === "loading") return;
    }
  }

  async #download(file: string, nowMs: number): Promise<void> {
    const entry: Entry = this.#entries.get(file) ?? {
      state: "loading",
      download: null,
      failures: 0,
      retryAt: 0,
    };
    this.#entries.set(file, entry);
    const download = new AbortController();
    entry.download = download;
    try {
      entry.trips = await this.#load(file, download.signal);
      entry.state = "ready";
    } catch (error) {
      if (download.signal.aborted) return;
      console.warn("Peabiru:", error);
      entry.state = "failed";
      entry.retryAt = nowMs + Math.min(FIRST_RETRY_MS * 2 ** entry.failures, LAST_RETRY_MS);
      entry.failures++;
    } finally {
      entry.download = null;
    }
  }
}
