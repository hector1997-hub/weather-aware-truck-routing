// Mirrors the JSON returned by the backend (see backend/routing/planner.py and heatmap.py).

export type RiskLevel = "Low" | "Moderate" | "High" | "Severe" | "No Travel";
export type RouteStatus = "Recommended" | "Alternative" | "Not recommended";

export interface PlanRequest {
  origin: string;
  destination: string;
  departure_time: string; // ISO 8601 with timezone
  load_weight_lb: number;
  interval_miles: 10 | 25 | 50;
}

export interface PlaceResult {
  label: string;
  lat: number;
  lon: number;
}

export interface Checkpoint {
  index: number;
  lat: number;
  lon: number;
  mile: number;
  segment_miles: number;
  eta: string;
  forecast_time: string;
  timezone: string; // IANA, e.g. "America/Denver"
  wind_mph: number;
  rain_in_per_hr: number;
  snow_in_per_hr: number;
  risk_level: RiskLevel;
  risk_score: number;
  causes: string[];
  load_rule_applied: boolean;
}

export interface RouteOption {
  id: string;
  rank: number;
  recommended: boolean;
  not_recommended: boolean;
  status: RouteStatus;
  source: "provider" | "detour";
  summary: string;
  distance_miles: number;
  duration_s: number;
  arrival_time: string;
  max_risk_level: RiskLevel;
  average_risk: number;
  miles_by_level: Record<RiskLevel, number>;
  geometry: { type: "LineString"; coordinates: [number, number][] };
  checkpoints: Checkpoint[];
}

/** Where the browser downloads the heatmap forecasts (hour 0 is fixed when planning). */
export interface HeatmapWeather {
  start_time: string;
  requests: string[]; // Open-Meteo URLs
}

/** POST /api/plan/prepare/: the trip is stored; the browser downloads these forecasts. */
export interface PrepareResponse {
  plan_id: string;
  weather_requests: string[]; // Open-Meteo URLs
}

export interface PlanResponse {
  plan_id: string; // pass to POST /api/heatmap/
  origin: PlaceResult;
  destination: PlaceResult;
  departure_time: string;
  load_weight_lb: number;
  interval_miles: number;
  provider: string;
  recommended_route_id: string | null;
  recommendation_reason: string | null;
  routes: RouteOption[];
  heatmap_weather?: HeatmapWeather;
}

/** POST /api/heatmap/: values are indexed [hour][point]; hour 0 = start_time. */
export interface HeatmapResponse {
  plan_id: string;
  start_time: string;
  hours: number;
  spacing_km: number;
  radius_km: number;
  load_weight_lb: number;
  points: [number, number][]; // [lat, lon]
  wind: number[][]; // mph
  rain: number[][]; // in/h
  snow: number[][]; // in/h
  risk: number[][]; // 0 Low ... 4 No Travel
}
