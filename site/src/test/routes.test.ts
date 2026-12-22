import { afterEach, describe, expect, it, vi } from "vitest";
import { loadRoutes } from "../replay/routes";

const routes = [
  { route_id: "1012-10", direction_id: 0, headsign: "Jd. Monte Belo" },
  { route_id: "1012-10", direction_id: 1, headsign: null },
];

function respond(body: unknown, status = 200) {
  const fetched = vi.fn(async () => new Response(JSON.stringify(body), { status }));
  vi.stubGlobal("fetch", fetched);
  return fetched;
}

afterEach(() => vi.unstubAllGlobals());

describe("loadRoutes", () => {
  it("downloads the file once, however many ask for it", async () => {
    const fetched = respond({ routes });
    const [first, second] = await Promise.all([loadRoutes("/a.json"), loadRoutes("/a.json")]);
    expect(first).toEqual(routes);
    expect(second).toBe(first);
    expect(await loadRoutes("/a.json")).toBe(first);
    expect(fetched).toHaveBeenCalledTimes(1);
  });

  it("refuses an error or another content, and tries again when asked again", async () => {
    respond({}, 404);
    await expect(loadRoutes("/b.json")).rejects.toThrow(/routes.*404/);
    respond({ hours: [] });
    await expect(loadRoutes("/b.json")).rejects.toThrow(/no routes/);
    respond({ routes });
    expect(await loadRoutes("/b.json")).toEqual(routes);
  });
});
