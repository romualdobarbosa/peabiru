import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";
import { DOUBLE_TAP_MS, loneTap } from "../panel/lone-tap";

describe("loneTap", () => {
  beforeEach(() => void vi.useFakeTimers());
  afterEach(() => void vi.useRealTimers());

  const start = () => {
    const action = vi.fn();
    const { press, tap } = loneTap(action);
    const fullTap = () => {
      press();
      tap();
    };
    return { action, press, fullTap };
  };

  it("acts after a tap, when no other can come", () => {
    const { action, fullTap } = start();
    fullTap();
    vi.advanceTimersByTime(DOUBLE_TAP_MS - 1);
    expect(action).not.toHaveBeenCalled();
    vi.advanceTimersByTime(1);
    expect(action).toHaveBeenCalledTimes(1);
  });

  it("does nothing with a double tap, and goes back to normal after it", () => {
    const { action, fullTap } = start();
    fullTap();
    vi.advanceTimersByTime(150);
    fullTap();
    vi.advanceTimersByTime(1000);
    expect(action).not.toHaveBeenCalled();
    fullTap();
    vi.advanceTimersByTime(1000);
    expect(action).toHaveBeenCalledTimes(1);
  });

  it("gives up when a drag begins right after the tap", () => {
    const { action, press, fullTap } = start();
    fullTap();
    press();
    vi.advanceTimersByTime(1000);
    expect(action).not.toHaveBeenCalled();
  });

  it("acts once for each of two slow taps", () => {
    const { action, fullTap } = start();
    fullTap();
    vi.advanceTimersByTime(1000);
    fullTap();
    vi.advanceTimersByTime(1000);
    expect(action).toHaveBeenCalledTimes(2);
  });
});
