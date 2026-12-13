import type { FeatureCollection, Point } from "geojson";

import type { HeatmapResponse, RouteOption } from "../api/types";

export type HeatVariable = "risk" | "wind" | "rain" | "snow";

interface VariableConfig {
  label: string;
  /** Values at the Moderate / High / Severe / No Travel boundaries (risk.py thresholds). */
  thresholds: [number, number, number, number];
  /** Legend tick labels for weights 0, .25, .5, .75, 1. */
  ticks: [string, string, string, string, string];
}

export const HEAT_VARIABLES: Record<HeatVariable, VariableConfig> = {
  risk: { label: "Risk", thresholds: [1, 2, 3, 4], ticks: ["Low", "Moderate", "High", "Severe", "No Travel"] },
  wind: { label: "Wind", thresholds: [25, 35, 45, 55], ticks: ["0", "25", "35", "45", "55+ mph"] },
  rain: { label: "Rain", thresholds: [0.1, 0.25, 0.5, 1], ticks: ["0", "0.10", "0.25", "0.50", "1+ in/h"] },
  snow: { label: "Snow", thresholds: [0.5, 1, 2, 3], ticks: ["0", "0.5", "1", "2", "3+ in/h"] },
};

export const HEAT_VARIABLE_ORDER: HeatVariable[] = ["risk", "wind", "rain", "snow"];

// Same palette as the checkpoints so a color means the same level everywhere.
// Heatmap density ~ weight (see heatmapIntensity), and weight .25/.5/.75/1 = Moderate/High/Severe/No Travel.
export const HEAT_COLOR_STOPS: [number, string][] = [
  [0, "rgba(46,125,50,0)"],
  [0.08, "rgba(46,125,50,0)"],
  [0.16, "rgba(46,125,50,0.40)"],
  [0.25, "rgba(249,168,37,0.70)"],
  [0.5, "rgba(239,108,0,0.80)"],
  [0.75, "rgba(198,40,40,0.85)"],
  [1, "rgba(74,20,140,0.90)"],
];

const RISK_WEIGHTS = [0.12, 0.25, 0.5, 0.75, 1];

/**
 * Map a value to 0-1 so each risk boundary lands on the same weight for every variable:
 * piecewise linear through 0 -> 0, Moderate -> .25, High -> .5, Severe -> .75, No Travel -> 1.
 */
export function heatWeight(variable: HeatVariable, value: number): number {
  if (variable === "risk") return RISK_WEIGHTS[Math.max(0, Math.min(4, Math.round(value)))];
  const bounds = [0, ...HEAT_VARIABLES[variable].thresholds];
  if (value <= 0) return 0;
  for (let i = 1; i < bounds.length; i++) {
    if (value < bounds[i]) {
      const t = (value - bounds[i - 1]) / (bounds[i] - bounds[i - 1]);
      return Math.round(((i - 1 + t) / 4) * 1000) / 1000;
    }
  }
  return 1;
}

export function propertyKey(variable: HeatVariable, hour: number): string {
  return `${variable}${hour}`;
}

/**
 * One feature per grid point carrying the weight of every variable at every hour
 * (e.g. "wind12"). The source is set once; the slider only changes which property
 * the layer reads, so moving it never sends new data to the map.
 */
export function heatmapGeoJSON(data: HeatmapResponse): FeatureCollection<Point, Record<string, number>> {
  return {
    type: "FeatureCollection",
    features: data.points.map(([lat, lon], p) => {
      const properties: Record<string, number> = {};
      for (const variable of HEAT_VARIABLE_ORDER) {
        const series = data[variable];
        for (let h = 0; h < data.hours; h++) properties[propertyKey(variable, h)] = heatWeight(variable, series[h][p]);
      }
      return { type: "Feature", geometry: { type: "Point", coordinates: [lon, lat] }, properties };
    }),
  };
}

const WORLD_CIRCUMFERENCE_KM = 40075.017;
const TILE_SIZE = 512; // MapLibre world width in px at zoom 0
export const RADIUS_PER_SPACING = 2; // each point's blur reaches ~2 grid steps

/** heatmap-radius that keeps the blur at RADIUS_PER_SPACING x grid spacing at every zoom. */
export function heatmapRadius(spacingKm: number, latitude: number): unknown[] {
  const pxPerKmAtZoom0 = TILE_SIZE / (WORLD_CIRCUMFERENCE_KM * Math.cos((latitude * Math.PI) / 180));
  const r0 = RADIUS_PER_SPACING * spacingKm * pxPerKmAtZoom0;
  return ["interpolate", ["exponential", 2], ["zoom"], 0, r0, 14, r0 * 2 ** 14];
}

/**
 * Intensity so that a uniform field of weight w renders with density ~w.
 * MapLibre's kernel is w * 0.3989 * exp(-4.5 (d/R)^2); summed over a grid of spacing s that is
 * ~0.2785 * (R/s)^2 * w, so we divide that factor out.
 */
export const HEATMAP_INTENSITY = 1 / (0.2785 * RADIUS_PER_SPACING ** 2);

const HOUR_MS = 3600 * 1000;

function hoursSince(startIso: string, iso: string): number {
  return (new Date(iso).getTime() - new Date(startIso).getTime()) / HOUR_MS;
}

/** Hours (relative to the heatmap start) during which the truck is on this route, clamped to 0..maxHour. */
export function truckWindow(
  route: RouteOption,
  departureIso: string,
  startIso: string,
  maxHour: number,
): [number, number] | null {
  const from = hoursSince(startIso, departureIso);
  const to = hoursSince(startIso, route.arrival_time);
  if (to < 0 || from > maxHour) return null;
  return [Math.max(0, from), Math.min(maxHour, to)];
}

/** Where the truck is at `hour`, interpolated between origin and checkpoints by ETA; null if not driving. */
export function truckPosition(
  route: RouteOption,
  departureIso: string,
  startIso: string,
  hour: number,
): [number, number] | null {
  const [originLon, originLat] = route.geometry.coordinates[0];
  const stops = [
    { t: hoursSince(startIso, departureIso), lon: originLon, lat: originLat },
    ...route.checkpoints.map((cp) => ({ t: hoursSince(startIso, cp.eta), lon: cp.lon, lat: cp.lat })),
  ];
  if (hour < stops[0].t || hour > stops[stops.length - 1].t) return null;
  for (let i = 1; i < stops.length; i++) {
    const a = stops[i - 1];
    const b = stops[i];
    if (hour <= b.t) {
      const f = b.t > a.t ? (hour - a.t) / (b.t - a.t) : 1;
      return [a.lon + (b.lon - a.lon) * f, a.lat + (b.lat - a.lat) * f];
    }
  }
  return null;
}
