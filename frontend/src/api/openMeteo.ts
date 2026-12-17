/**
 * Downloads Open-Meteo forecasts from the browser.
 *
 * Open-Meteo's free quota is per IP address, and free hosting shares outbound IPs between many
 * apps, so the backend hands out the exact request URLs and the browser fetches them with the
 * user's own IP. The browser only relays the data: unit checks, risk and ranking stay on the
 * backend.
 */

/** One location as Open-Meteo returns it, trimmed to what the backend reads. */
export interface RelayedForecast {
  latitude: number;
  longitude: number;
  timezone?: string;
  hourly_units: Record<string, string>;
  hourly: Record<string, (number | null)[]>;
}

export class OpenMeteoError extends Error {
  constructor(
    message: string,
    readonly detail?: string,
  ) {
    super(message);
    this.name = "OpenMeteoError";
  }
}

type FetchFn = (url: string) => Promise<Response>;

function trim(location: Record<string, unknown>): RelayedForecast {
  const { latitude, longitude, timezone, hourly_units, hourly } = location;
  return { latitude, longitude, timezone, hourly_units, hourly } as RelayedForecast;
}

async function fetchOne(url: string, fetchFn: FetchFn): Promise<RelayedForecast[]> {
  let response: Response;
  try {
    response = await fetchFn(url);
  } catch {
    throw new OpenMeteoError("Couldn't reach the Open-Meteo weather service from this browser.");
  }
  const body: unknown = await response.json().catch(() => undefined);
  if (!response.ok) {
    const reason = (body as { reason?: unknown } | undefined)?.reason;
    const detail = typeof reason === "string" ? reason : undefined;
    if (response.status === 429) {
      throw new OpenMeteoError("Open-Meteo's daily request limit for your network is used up.", detail);
    }
    throw new OpenMeteoError(`Open-Meteo returned HTTP ${response.status}.`, detail);
  }
  // A single location comes back as an object, several as a list.
  const locations = Array.isArray(body) ? body : [body];
  return locations.map((location) => trim(location as Record<string, unknown>));
}

/** Fetch every URL in parallel; forecasts come back in URL order, then location order. */
export async function fetchForecasts(urls: string[], fetchFn: FetchFn = fetch): Promise<RelayedForecast[]> {
  const batches = await Promise.all(urls.map((url) => fetchOne(url, fetchFn)));
  return batches.flat();
}
