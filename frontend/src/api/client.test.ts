import { afterEach, describe, expect, it, vi } from "vitest";

import { ApiError, fetchHeatmap, planTrip, toApiError } from "./client";
import type { PlanRequest } from "./types";

describe("toApiError", () => {
  it("maps DRF field errors", () => {
    const err = toApiError(400, { interval_miles: ["Must be one of 10, 25 or 50 miles."] });
    expect(err.fieldErrors.interval_miles).toBe("Must be one of 10, 25 or 50 miles.");
    expect(err.message).toBe("Please check the highlighted fields.");
  });

  it("uses the detail of a 400 (e.g. place not found)", () => {
    const err = toApiError(400, { detail: "Could not find a location for 'Atlantis'." });
    expect(err.message).toContain("Atlantis");
  });

  it("uses non-field errors as the message", () => {
    expect(toApiError(400, { non_field_errors: ["Origin and destination must be different."] }).message).toBe(
      "Origin and destination must be different.",
    );
  });

  it("explains upstream outages and keeps the technical detail", () => {
    const err = toApiError(502, { detail: "OSRM returned HTTP 503" });
    expect(err.message).toMatch(/not responding/);
    expect(err.detail).toBe("OSRM returned HTTP 503");
  });

  it("handles unexpected errors without a body", () => {
    expect(toApiError(500, undefined).message).toMatch(/HTTP 500/);
  });
});

const request: PlanRequest = {
  origin: "Dallas, TX",
  destination: "Denver, CO",
  departure_time: "2026-12-14T08:00:00-06:00",
  load_weight_lb: 35000,
  interval_miles: 25,
};

const json = (body: unknown, status = 200) =>
  new Response(JSON.stringify(body), { status, headers: { "Content-Type": "application/json" } });

const forecast = { latitude: 33, longitude: -97, hourly_units: {}, hourly: {} };

/** Fake network: Open-Meteo answers via `openMeteo`, the backend via `backend(path, body)`. */
function stubNetwork(openMeteo: () => Response, backend: (path: string, body: unknown) => Response) {
  const calls: string[] = [];
  vi.stubGlobal(
    "fetch",
    vi.fn(async (url: string, init?: RequestInit) => {
      if (url.startsWith("https://api.open-meteo.com")) {
        calls.push("open-meteo");
        return openMeteo();
      }
      const path = new URL(url).pathname;
      calls.push(path);
      return backend(path, init?.body ? JSON.parse(String(init.body)) : undefined);
    }),
  );
  return calls;
}

afterEach(() => {
  vi.unstubAllGlobals();
});

describe("planTrip", () => {
  it("downloads the weather in the browser and relays it to the backend", async () => {
    let relayed: unknown;
    const calls = stubNetwork(
      () => json([forecast]),
      (path, body) => {
        if (path === "/api/plan/prepare/") {
          return json({ plan_id: "p1", weather_requests: ["https://api.open-meteo.com/v1/forecast?a"] });
        }
        relayed = body;
        return json({ plan_id: "p1", routes: [] });
      },
    );
    const plan = await planTrip(request);
    expect(calls).toEqual(["/api/plan/prepare/", "open-meteo", "/api/plan/assess/"]);
    expect(relayed).toEqual({ plan_id: "p1", forecasts: [forecast] });
    expect(plan.plan_id).toBe("p1");
  });

  it("lets the backend fetch the weather when the browser can't reach Open-Meteo", async () => {
    const calls = stubNetwork(
      () => json({ reason: "Daily API request limit exceeded." }, 429),
      (path) =>
        path === "/api/plan/prepare/"
          ? json({ plan_id: "p1", weather_requests: ["https://api.open-meteo.com/v1/forecast?a"] })
          : json({ plan_id: "p2", routes: [] }),
    );
    const plan = await planTrip(request);
    expect(calls).toEqual(["/api/plan/prepare/", "open-meteo", "/api/plan/"]);
    expect(plan.plan_id).toBe("p2");
  });

  it("does not hide backend errors behind the fallback", async () => {
    stubNetwork(
      () => json([forecast]),
      (path) =>
        path === "/api/plan/prepare/"
          ? json({ plan_id: "p1", weather_requests: ["https://api.open-meteo.com/v1/forecast?a"] })
          : json({ detail: "This plan has expired. Plan the trip again." }, 404),
    );
    await expect(planTrip(request)).rejects.toThrow(ApiError);
  });
});

describe("fetchHeatmap", () => {
  const weather = { start_time: "2026-12-14T14:00:00+00:00", requests: ["https://api.open-meteo.com/v1/forecast?h"] };

  it("relays browser-downloaded forecasts", async () => {
    let body: unknown;
    const calls = stubNetwork(
      () => json([forecast]),
      (_path, sent) => {
        body = sent;
        return json({ plan_id: "p1" });
      },
    );
    await fetchHeatmap("p1", weather);
    expect(calls).toEqual(["open-meteo", "/api/heatmap/"]);
    expect(body).toEqual({ plan_id: "p1", forecasts: [forecast] });
  });

  it("falls back to the server when Open-Meteo fails, or when there are no URLs", async () => {
    const calls = stubNetwork(
      () => json({}, 500),
      () => json({ plan_id: "p1" }),
    );
    await fetchHeatmap("p1", weather);
    await fetchHeatmap("p1");
    expect(calls).toEqual(["open-meteo", "/api/heatmap/", "/api/heatmap/"]);
  });
});
