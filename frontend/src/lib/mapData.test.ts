import { describe, expect, it } from "vitest";

import type { RouteOption } from "../api/types";
import { routesBounds } from "./geo";
import { checkpointsGeoJSON, routesGeoJSON } from "./mapData";
import { RISK_COLORS } from "./risk";

function route(id: string, recommended: boolean, coords: [number, number][]): RouteOption {
  return {
    id,
    rank: 1,
    recommended,
    not_recommended: false,
    status: recommended ? "Recommended" : "Alternative",
    source: "provider",
    summary: "",
    distance_miles: 0,
    duration_s: 0,
    arrival_time: "",
    max_risk_level: "Low",
    average_risk: 0,
    miles_by_level: { Low: 0, Moderate: 0, High: 0, Severe: 0, "No Travel": 0 },
    geometry: { type: "LineString", coordinates: coords },
    checkpoints: coords.map(([lon, lat], index) => ({
      index, lat, lon, mile: index, segment_miles: 1, eta: "", forecast_time: "", timezone: "UTC",
      wind_mph: 0, rain_in_per_hr: 0, snow_in_per_hr: 0,
      risk_level: index === 0 ? "Severe" : "Low", risk_score: 0, causes: [], load_rule_applied: false,
    })),
  };
}

const routes = [
  route("route-1", false, [[-97, 32], [-100, 35]]),
  route("route-2", true, [[-96, 33], [-105, 40]]),
  route("route-3", false, [[-98, 31], [-101, 36]]),
];

describe("routesGeoJSON", () => {
  it("draws the active route last and dims the others", () => {
    const fc = routesGeoJSON(routes, "route-3");
    expect(fc.features.map((f) => f.properties.id)).toEqual(["route-1", "route-2", "route-3"]);
    expect(fc.features.map((f) => f.properties.dimmed)).toEqual([true, true, false]);
  });

  it("draws the recommended route on top when nothing is active, without dimming", () => {
    const fc = routesGeoJSON(routes, null);
    expect(fc.features.at(-1)?.properties.id).toBe("route-2");
    expect(fc.features.every((f) => !f.properties.dimmed)).toBe(true);
  });
});

describe("checkpointsGeoJSON", () => {
  it("colors by risk and puts the focused route's points last", () => {
    const fc = checkpointsGeoJSON(routes, "route-1");
    expect(fc.features).toHaveLength(6);
    expect(fc.features.slice(-2).every((f) => f.properties.routeId === "route-1" && f.properties.focus)).toBe(true);
    expect(fc.features.find((f) => f.properties.routeId === "route-1" && f.properties.index === 0)?.properties.color).toBe(
      RISK_COLORS.Severe,
    );
  });
});

describe("routesBounds", () => {
  it("covers every route", () => {
    expect(routesBounds(routes)).toEqual([[-105, 31], [-96, 40]]);
    expect(routesBounds([])).toBeNull();
  });
});
