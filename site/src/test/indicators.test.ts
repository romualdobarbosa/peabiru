import { afterEach, describe, expect, it, vi } from "vitest";
import { loadIndicators } from "../replay/indicators";

const hours = Array.from({ length: 24 }, (_, hour) => ({
  hour,
  speed_kmh: hour === 14 ? 13.332 : null,
  corridor_speed_kmh: null,
  outside_corridor_speed_kmh: null,
  average_wait_secs: null,
  scheduled_wait_secs: null,
}));
const respond = (body: unknown, status = 200) =>
  vi.stubGlobal("fetch", async () => new Response(JSON.stringify(body), { status }));

afterEach(() => vi.unstubAllGlobals());

describe("loadIndicators", () => {
  it("reads the 24 hours, and keeps null what has no data", async () => {
    respond({ hours });
    const indicators = await loadIndicators("/indicators.json");
    expect(indicators.hours[14]!.speed_kmh).toBe(13.332);
    expect(indicators.hours[3]!.speed_kmh).toBeNull();
  });

  it("refuses an error, and hours out of place", async () => {
    respond({}, 404);
    await expect(loadIndicators("/indicators.json")).rejects.toThrow(/indicators.*404/);
    respond({ hours: hours.slice(1) });
    await expect(loadIndicators("/indicators.json")).rejects.toThrow(/24 hours/);
  });
});
