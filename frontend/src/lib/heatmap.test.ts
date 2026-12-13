import { describe, expect, it } from "vitest";

import type { HeatmapResponse, RouteOption } from "../api/types";
import { heatmapGeoJSON, heatmapRadius, heatWeight, truckPosition, truckWindow } from "./heatmap";

describe("heatWeight", () => {
  it("puts every risk boundary on the same weight for each variable", () => {
    expect([0, 25, 35, 45, 55].map((v) => heatWeight("wind", v))).toEqual([0, 0.25, 0.5, 0.75, 1]);
    expect([0.1, 0.25, 0.5, 1].map((v) => heatWeight("rain", v))).toEqual([0.25, 0.5, 0.75, 1]);
    expect([0.5, 1, 2, 3].map((v) => heatWeight("snow", v))).toEqual([0.25, 0.5, 0.75, 1]);
  });

  it("interpolates inside a band and clamps above No Travel", () => {
    expect(heatWeight("wind", 30)).toBe(0.375);
    expect(heatWeight("wind", 80)).toBe(1);
    expect(heatWeight("rain", 0)).toBe(0);
  });

  it("maps risk levels to fixed weights, Low faint but visible", () => {
    expect([0, 1, 2, 3, 4].map((v) => heatWeight("risk", v))).toEqual([0.12, 0.25, 0.5, 0.75, 1]);
  });
});

const data: HeatmapResponse = {
  plan_id: "p",
  start_time: "2026-12-14T08:00:00+00:00",
  hours: 2,
  spacing_km: 20,
  radius_km: 40,
  load_weight_lb: 35000,
  points: [
    [33, -97],
    [34, -98],
  ],
  wind: [
    [10, 25],
    [35, 60],
  ],
  rain: [
    [0, 0.25],
    [0, 0],
  ],
  snow: [
    [0, 0],
    [3.5, 0],
  ],
  risk: [
    [0, 2],
    [4, 4],
  ],
};

describe("heatmapGeoJSON", () => {
  it("builds one point per grid cell with every variable/hour as a property", () => {
    const fc = heatmapGeoJSON(data);
    expect(fc.features).toHaveLength(2);
    expect(fc.features[1].geometry.coordinates).toEqual([-98, 34]);
    const props = fc.features[1].properties;
    expect(props.wind0).toBe(0.25);
    expect(props.wind1).toBe(1);
    expect(props.rain0).toBe(0.5);
    expect(props.risk0).toBe(0.5);
    expect(Object.keys(props)).toHaveLength(4 * 2);
  });
});

describe("heatmapRadius", () => {
  it("doubles with each zoom level and scales with spacing", () => {
    const [, , , z0, r0, z14, r14] = heatmapRadius(20, 0) as number[];
    expect(z0).toBe(0);
    expect(z14).toBe(14);
    expect(r14 / r0).toBe(2 ** 14);
    const [, , , , r0double] = heatmapRadius(40, 0) as number[];
    expect(r0double).toBeCloseTo(2 * r0);
  });
});

const route = {
  arrival_time: "2026-12-14T12:00:00+00:00",
  geometry: { type: "LineString", coordinates: [[-97, 33], [-99, 35]] },
  checkpoints: [
    { eta: "2026-12-14T11:00:00+00:00", lon: -98, lat: 34 },
    { eta: "2026-12-14T12:00:00+00:00", lon: -99, lat: 35 },
  ],
} as unknown as RouteOption;
const DEPARTURE = "2026-12-14T10:00:00+00:00";
const START = "2026-12-14T08:00:00+00:00";

describe("truck on the corridor", () => {
  it("window spans departure to arrival, relative to the heatmap start", () => {
    expect(truckWindow(route, DEPARTURE, START, 48)).toEqual([2, 4]);
    expect(truckWindow(route, DEPARTURE, START, 3)).toEqual([2, 3]);
  });

  it("interpolates the truck position by ETA and hides it outside the trip", () => {
    expect(truckPosition(route, DEPARTURE, START, 2)).toEqual([-97, 33]);
    expect(truckPosition(route, DEPARTURE, START, 2.5)).toEqual([-97.5, 33.5]);
    expect(truckPosition(route, DEPARTURE, START, 4)).toEqual([-99, 35]);
    expect(truckPosition(route, DEPARTURE, START, 1)).toBeNull();
    expect(truckPosition(route, DEPARTURE, START, 5)).toBeNull();
  });
});
