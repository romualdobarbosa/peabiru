import type { Map as MapLibreMap } from "maplibre-gl";
import { expect, it, vi } from "vitest";
import { addCorridors } from "../layers/corridors";

it("draws the corridors as a thin line under the layer it receives", () => {
  const map = { addSource: vi.fn(), addLayer: vi.fn() };
  addCorridors(map as unknown as MapLibreMap, "https://example.test/reference.json", "names");
  expect(map.addSource).toHaveBeenCalledWith("corridors", {
    type: "geojson",
    data: "https://example.test/reference.json",
  });
  expect(map.addLayer).toHaveBeenCalledWith(
    expect.objectContaining({ id: "corridors", type: "line", source: "corridors" }),
    "names",
  );
});
