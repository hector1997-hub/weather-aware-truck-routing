import type { RiskLevel } from "../api/types";

export const RISK_LEVELS: RiskLevel[] = ["Low", "Moderate", "High", "Severe", "No Travel"];

export const RISK_COLORS: Record<RiskLevel, string> = {
  Low: "#2e7d32",
  Moderate: "#f9a825",
  High: "#ef6c00",
  Severe: "#c62828",
  "No Travel": "#4a148c",
};

// Route colors are deliberately not green/yellow/orange/red/purple so they never read as risk.
const ROUTE_COLORS = ["#1d4ed8", "#0891b2", "#475569"];

export function routeColor(routeId: string): string {
  const n = Number(routeId.split("-").pop());
  return ROUTE_COLORS[(Number.isFinite(n) ? n - 1 : 0) % ROUTE_COLORS.length];
}

const CAUSE_LABELS: Record<string, string> = {
  wind: "Wind",
  rain: "Rain",
  snow: "Snow",
  "wind+load": "Wind + heavy load",
};

export function describeCauses(causes: string[]): string {
  return causes.length ? causes.map((c) => CAUSE_LABELS[c] ?? c).join(", ") : "No hazard";
}
