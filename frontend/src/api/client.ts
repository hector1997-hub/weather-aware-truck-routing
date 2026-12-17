import { fetchForecasts, OpenMeteoError } from "./openMeteo";
import type { HeatmapResponse, HeatmapWeather, PlanRequest, PlanResponse, PrepareResponse } from "./types";

export const API_URL = (import.meta.env.VITE_API_URL ?? "http://127.0.0.1:8000").replace(/\/$/, "");

export type FieldErrors = Partial<Record<keyof PlanRequest, string>>;

/** A failed request, already translated into something we can show the user. */
export class ApiError extends Error {
  constructor(
    message: string,
    readonly fieldErrors: FieldErrors = {},
    readonly detail?: string,
  ) {
    super(message);
    this.name = "ApiError";
  }
}

type ErrorBody = Record<string, unknown> | undefined;

function firstMessage(value: unknown): string | undefined {
  if (typeof value === "string") return value;
  if (Array.isArray(value) && typeof value[0] === "string") return value[0];
  return undefined;
}

/** Turn an HTTP status + DRF error body into a friendly ApiError. */
export function toApiError(status: number, body: ErrorBody): ApiError {
  const detail = firstMessage(body?.detail);
  if (status === 400) {
    if (detail) return new ApiError(detail);
    const fieldErrors: FieldErrors = {};
    for (const key of ["origin", "destination", "departure_time", "load_weight_lb", "interval_miles"] as const) {
      const msg = firstMessage(body?.[key]);
      if (msg) fieldErrors[key] = msg;
    }
    const general = firstMessage(body?.non_field_errors);
    return new ApiError(general ?? "Please check the highlighted fields.", fieldErrors);
  }
  if (status === 404 && detail) return new ApiError(detail);
  if (status === 502) {
    return new ApiError(
      "The routing or weather service is not responding right now. Please try again in a minute.",
      {},
      detail,
    );
  }
  return new ApiError(`Something went wrong on the server (HTTP ${status}). Please try again.`, {}, detail);
}

async function postJson<T>(path: string, payload: unknown): Promise<T> {
  let response: Response;
  try {
    response = await fetch(`${API_URL}${path}`, {
      method: "POST",
      headers: { "Content-Type": "application/json", Accept: "application/json" },
      body: JSON.stringify(payload),
    });
  } catch {
    throw new ApiError(`Can't reach the planning server at ${API_URL}. Is the backend running?`);
  }
  const body = await response.json().catch(() => undefined);
  if (!response.ok) throw toApiError(response.status, body);
  return body as T;
}

/** GET /api/health/. Waits up to 90 s, because a sleeping free-tier server takes a while to boot. */
export async function checkHealth(): Promise<true> {
  const response = await fetch(`${API_URL}/api/health/`, { signal: AbortSignal.timeout(90_000) });
  if (!response.ok) throw new Error(`Health check failed (HTTP ${response.status})`);
  return true;
}

/**
 * Plan a trip, downloading the weather in the browser (see openMeteo.ts):
 * prepare (routes + Open-Meteo URLs) -> Open-Meteo -> assess (risk + ranking).
 * If this browser can't get the forecasts, the backend fetches them instead (POST /api/plan/).
 */
export async function planTrip(request: PlanRequest): Promise<PlanResponse> {
  const prepared = await postJson<PrepareResponse>("/api/plan/prepare/", request);
  let forecasts;
  try {
    forecasts = await fetchForecasts(prepared.weather_requests);
  } catch (err) {
    if (err instanceof OpenMeteoError) return postJson<PlanResponse>("/api/plan/", request);
    throw err;
  }
  return postJson<PlanResponse>("/api/plan/assess/", { plan_id: prepared.plan_id, forecasts });
}

/** Heatmap from forecasts downloaded in the browser, or fetched by the backend as a fallback. */
export async function fetchHeatmap(planId: string, weather?: HeatmapWeather): Promise<HeatmapResponse> {
  if (weather) {
    try {
      const forecasts = await fetchForecasts(weather.requests);
      return await postJson<HeatmapResponse>("/api/heatmap/", { plan_id: planId, forecasts });
    } catch (err) {
      if (!(err instanceof OpenMeteoError)) throw err;
    }
  }
  return postJson<HeatmapResponse>("/api/heatmap/", { plan_id: planId });
}
