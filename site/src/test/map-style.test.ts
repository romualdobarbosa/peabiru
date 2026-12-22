import { createExpression, validateStyleMin } from "@maplibre/maplibre-gl-style-spec";
import { describe, expect, it } from "vitest";
import darkStyle from "../style/openfreemap-dark.json";
import { buildMapStyle, PORTUGUESE_NAME } from "../style/map-style";

function labelFor(properties: Record<string, string>): unknown {
  const parsed = createExpression(PORTUGUESE_NAME, "layers[0].layout.text-field");
  if (parsed.result === "error") throw new Error(JSON.stringify(parsed.value));
  return parsed.value.evaluate({ zoom: 12 }, { type: "Point", properties });
}

describe("PORTUGUESE_NAME", () => {
  it("prefers the Portuguese name", () => {
    expect(labelFor({ name: "Asunción", "name:pt": "Assunção" })).toBe("Assunção");
  });

  it("falls back to the local name, never to the English one", () => {
    expect(labelFor({ name: "Sé", name_en: "See" })).toBe("Sé");
  });

  it("uses the local name when the Portuguese one has a Wikipedia-style suffix", () => {
    expect(labelFor({ name: "Pinheiros", "name:pt": "Pinheiros (bairro)" })).toBe("Pinheiros");
  });
});

describe("buildMapStyle", () => {
  const style = buildMapStyle("/inter.woff2");
  const ids = style.layers.map((layer) => layer.id);

  it("is a valid MapLibre style", () => {
    expect(validateStyleMin(style)).toEqual([]);
  });

  it("leaves no label reading the English name", () => {
    expect(JSON.stringify(darkStyle)).toContain("name_en");
    expect(JSON.stringify(style.layers)).not.toContain("name_en");
  });

  it("asks for no icon that the sprite does not have", () => {
    expect(JSON.stringify(darkStyle)).toContain("circle-11");
    expect(JSON.stringify(style.layers)).not.toContain("circle-11");
  });

  it("keeps road numbers as labels of the motorways", () => {
    const motorway = style.layers.find((layer) => layer.id === "highway_name_motorway");
    expect(motorway?.layout).toMatchObject({ "text-field": ["to-string", ["get", "ref"]] });
  });

  it("draws every label with a font that is mapped to Inter", () => {
    const fonts = style.layers
      .filter((layer) => layer.type === "symbol")
      .map((layer) => layer.layout?.["text-font"]);
    expect(fonts.length).toBeGreaterThan(0);
    for (const font of fonts) {
      expect(font).toEqual(["Noto Sans Regular"]);
    }
    expect(style["font-faces"]).toEqual({ "Noto Sans Regular": "/inter.woff2" });
  });

  it("puts the rail layer above the roads and below the place names", () => {
    const rail = ids.indexOf("rail");
    expect(rail).toBeGreaterThan(ids.indexOf("highway_motorway_inner"));
    expect(rail).toBeLessThan(ids.findIndex((id) => id.startsWith("place_")));
  });

  it("drops the original railways, boundaries and one-way arrows", () => {
    expect(ids.filter((id) => /railway|boundary|oneway/.test(id))).toEqual([]);
  });

  it("does not change the versioned base style", () => {
    const before = JSON.stringify(darkStyle);
    buildMapStyle("/other.woff2");
    expect(JSON.stringify(darkStyle)).toBe(before);
  });
});
