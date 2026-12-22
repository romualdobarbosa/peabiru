import { type Segment, segmentAt } from "./timeline";

/** Above this between two frames, the tab was hidden or the machine stopped. */
const MAX_FRAME_MS = 250;

/** Seconds of the run that pass in a real second, at the beginning. */
export function openingSpeed(prefersReducedMotion: boolean): number {
  return prefersReducedMotion ? 60 : 240;
}

/** The time of the replay, which goes around the run in a loop. */
export class ReplayClock {
  /** Seconds of the run that pass in a real second. */
  speed = openingSpeed(false);
  readonly #segments: Segment[];
  readonly #end: number;
  #time: number;
  #isPlaying = true;
  #waitingFor: Segment | null = null;

  constructor(segments: Segment[], time: number) {
    this.#segments = segments;
    this.#end = segments.at(-1)!.end;
    this.#time = time;
  }

  /** Seconds since `time_origin`. */
  get time(): number {
    return this.#time;
  }

  get isPlaying(): boolean {
    return this.#isPlaying;
  }

  /** The part of the run that is playing. */
  get segment(): Segment {
    return this.#segments[segmentAt(this.#segments, this.#time)]!;
  }

  /** The part that comes after the one that is playing. */
  get nextSegment(): Segment {
    const next = segmentAt(this.#segments, this.#time) + 1;
    return this.#segments[next % this.#segments.length]!;
  }

  /** The part whose data the clock is waiting for, if it is. */
  get waitingFor(): Segment | null {
    return this.#waitingFor;
  }

  play(): void {
    this.#isPlaying = true;
  }

  pause(): void {
    this.#isPlaying = false;
    this.#waitingFor = null;
  }

  /** Goes to a second of the run, playing or not. */
  seek(time: number): void {
    this.#time = Math.min(Math.max(time, 0), this.#end - 1);
    this.#waitingFor = null;
  }

  /**
   * Moves by the real time since the last frame. It never skips the first second of a
   * part, and stands still if the part it would be in cannot be entered yet.
   */
  advance(elapsedMs: number, canEnter: (segment: Segment) => boolean): void {
    if (!this.#isPlaying) return;
    let segment = this.segment;
    let time = this.#time + (Math.min(elapsedMs, MAX_FRAME_MS) / 1000) * this.speed;
    if (time >= segment.end) {
      segment = this.nextSegment;
      time = segment.start;
    }
    if (canEnter(segment)) {
      this.#time = time;
      this.#waitingFor = null;
    } else {
      this.#waitingFor = segment;
    }
  }
}
