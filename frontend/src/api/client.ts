import type { PlanRequest, PlanResponse } from "./types";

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
  if (status === 502) {
    return new ApiError(
      "The routing or weather service is not responding right now. Please try again in a minute.",
      {},
      detail,
    );
  }
  return new ApiError(`Something went wrong on the server (HTTP ${status}). Please try again.`, {}, detail);
}

export async function planTrip(request: PlanRequest): Promise<PlanResponse> {
  let response: Response;
  try {
    response = await fetch(`${API_URL}/api/plan/`, {
      method: "POST",
      headers: { "Content-Type": "application/json", Accept: "application/json" },
      body: JSON.stringify(request),
    });
  } catch {
    throw new ApiError(`Can't reach the planning server at ${API_URL}. Is the backend running?`);
  }
  const body = await response.json().catch(() => undefined);
  if (!response.ok) throw toApiError(response.status, body);
  return body as PlanResponse;
}
