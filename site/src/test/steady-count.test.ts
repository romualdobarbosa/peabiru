import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";
import { STEADY_MS, steadyCount } from "../panel/steady-count";

describe("steadyCount", () => {
  beforeEach(() => vi.useFakeTimers());
  afterEach(() => vi.useRealTimers());

  const start = (first: number) => {
    const shown: number[] = [];
    const count = steadyCount((value) => shown.push(value));
    count.write(first);
    return { count, shown };
  };

  it("shows the first count at once, and leaves out one that lasts only an instant", () => {
    const { count, shown } = start(16);
    count.write(15);
    vi.advanceTimersByTime(STEADY_MS - 1);
    count.write(16);
    vi.advanceTimersByTime(STEADY_MS * 2);
    expect(shown).toEqual([16]);
  });

  it("gets to the real count, also if no other frame comes or if it goes on changing", () => {
    const { count, shown } = start(16);
    count.write(15);
    vi.advanceTimersByTime(STEADY_MS / 2);
    count.write(14);
    vi.advanceTimersByTime(STEADY_MS / 2);
    expect(shown).toEqual([16, 14]);
  });

  it("does not wait after a reset, nor bring back the count of before", () => {
    const { count, shown } = start(16);
    count.write(15);
    count.reset();
    vi.advanceTimersByTime(STEADY_MS * 2);
    count.write(3);
    expect(shown).toEqual([16, 3]);
  });
});
