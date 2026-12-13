// Mirrors the JSON returned by POST /api/plan/ (see backend/routing/planner.py).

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

export interface PlanResponse {
  origin: PlaceResult;
  destination: PlaceResult;
  departure_time: string;
  load_weight_lb: number;
  interval_miles: number;
  provider: string;
  recommended_route_id: string | null;
  recommendation_reason: string | null;
  routes: RouteOption[];
}
