import { describe, expect, it, vi } from "vitest";

import { fetchForecasts, OpenMeteoError } from "./openMeteo";

const location = (lat: number) => ({
  latitude: lat,
  longitude: -97,
  timezone: "America/Chicago",
  elevation: 150, // dropped before relaying
  generationtime_ms: 0.4,
  hourly_units: { time: "unixtime", wind_speed_10m: "mp/h" },
  hourly: { time: [0, 3600], wind_speed_10m: [5, 6] },
});

const json = (body: unknown, status = 200) =>
  new Response(JSON.stringify(body), { status, headers: { "Content-Type": "application/json" } });

describe("fetchForecasts", () => {
  it("fetches every URL and keeps URL order, then location order", async () => {
    const fetchFn = vi.fn(async (url: string) =>
      url.includes("a") ? json([location(1), location(2)]) : json(location(3)),
    );
    const forecasts = await fetchForecasts(["https://x/a", "https://x/b"], fetchFn);
    expect(fetchFn).toHaveBeenCalledTimes(2);
    expect(forecasts.map((f) => f.latitude)).toEqual([1, 2, 3]);
  });

  it("relays only the fields the backend reads", async () => {
    const [forecast] = await fetchForecasts(["https://x/b"], async () => json(location(3)));
    expect(Object.keys(forecast).sort()).toEqual(["hourly", "hourly_units", "latitude", "longitude", "timezone"]);
  });

  it("explains Open-Meteo's daily limit (HTTP 429)", async () => {
    const fetchFn = async () => json({ error: true, reason: "Daily API request limit exceeded." }, 429);
    const err = await fetchForecasts(["https://x/a"], fetchFn).catch((e: unknown) => e);
    expect(err).toBeInstanceOf(OpenMeteoError);
    expect((err as OpenMeteoError).message).toMatch(/daily request limit/);
    expect((err as OpenMeteoError).detail).toBe("Daily API request limit exceeded.");
  });

  it("turns network failures into an OpenMeteoError", async () => {
    const fetchFn = async () => {
      throw new TypeError("Failed to fetch");
    };
    await expect(fetchForecasts(["https://x/a"], fetchFn)).rejects.toBeInstanceOf(OpenMeteoError);
  });
});
