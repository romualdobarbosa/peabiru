import { describe, expect, it } from "vitest";
import { openingSpeed, ReplayClock } from "../replay/clock";

const part = (hour: number, start: number, end: number) => ({ hour, file: `${hour}`, start, end });
const SEGMENTS = [part(13, 0, 1000), part(14, 1000, 4600), part(15, 4600, 5000)];
const always = () => true;

function clockAt(time: number, speed = 60): ReplayClock {
  const clock = new ReplayClock(SEGMENTS, time);
  clock.speed = speed;
  return clock;
}

describe("openingSpeed", () => {
  it("is the lowest one for who asks for less motion", () => {
    expect(openingSpeed(true)).toBe(60);
    expect(openingSpeed(false)).toBe(240);
  });
});

describe("ReplayClock", () => {
  it("begins playing at the time it receives", () => {
    const clock = new ReplayClock(SEGMENTS, 1200);
    expect(clock).toMatchObject({ time: 1200, isPlaying: true });
    expect(clock.segment.hour).toBe(14);
  });

  it("runs at the speed, and changes it without a jump", () => {
    const clock = clockAt(100);
    clock.advance(100, always);
    expect(clock.time).toBeCloseTo(106);
    clock.speed = 600;
    expect(clock.time).toBeCloseTo(106);
    clock.advance(50, always);
    expect(clock.time).toBeCloseTo(136);
  });

  it("stands while paused, and still goes where it is told", () => {
    const clock = clockAt(100);
    clock.pause();
    clock.advance(100, always);
    expect(clock.time).toBe(100);
    clock.seek(4700);
    expect(clock).toMatchObject({ time: 4700, isPlaying: false });
    expect(clock.segment.hour).toBe(15);
    clock.play();
    clock.advance(100, always);
    expect(clock.time).toBeCloseTo(4706);
  });

  it("does not leap after a hidden tab", () => {
    const clock = clockAt(100, 60);
    clock.advance(3_600_000, always);
    expect(clock.time).toBeLessThanOrEqual(100 + 0.25 * 60);
  });

  it("enters each hour by its first second", () => {
    const clock = clockAt(999, 600);
    clock.advance(100, always);
    expect(clock.time).toBe(1000);
    expect(clock.segment.hour).toBe(14);
  });

  it("goes back to the beginning after the last hour", () => {
    const clock = clockAt(4999, 600);
    clock.advance(100, always);
    expect(clock.time).toBe(0);
  });

  it("waits at the turn until the next hour is there", () => {
    const clock = clockAt(999, 600);
    clock.advance(100, (segment) => segment.hour === 13);
    expect(clock.time).toBe(999);
    expect(clock.waitingFor?.hour).toBe(14);
    clock.advance(100, always);
    expect(clock.time).toBe(1000);
    expect(clock.waitingFor).toBeNull();
  });

  it("waits inside an hour that is not there after a jump", () => {
    const clock = clockAt(100);
    clock.seek(4700);
    clock.advance(100, () => false);
    expect(clock.time).toBe(4700);
    expect(clock.waitingFor?.hour).toBe(15);
  });

  it("keeps a jump inside the run", () => {
    const clock = clockAt(100);
    clock.seek(-5);
    expect(clock.time).toBe(0);
    clock.seek(5000);
    expect(clock.time).toBeLessThan(5000);
    expect(clock.segment.hour).toBe(15);
  });
});
