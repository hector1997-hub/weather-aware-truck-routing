# Weather-Aware Truck Routing

A web app that helps a truck driver or dispatcher choose the safest route for a trip. You enter an
origin, a destination, a departure time and the cargo weight. The app finds 3 route options, checks
the weather forecast **at the time the truck will actually reach each point of the route**, rates
the risk with a fixed rule table and recommends one route.

- **Live app:** https://weather-aware-truck-routing-99s4.vercel.app
- **Video walkthrough:** TODO: add the Loom URL here
- **API:** https://weather-aware-truck-routing-api-ohio.onrender.com (health check:
  [`/api/health/`](https://weather-aware-truck-routing-api-ohio.onrender.com/api/health/))

> The backend runs on Render's free plan, which sleeps after about 15 idle minutes. The first
> request after that can take up to a minute. The app shows a "Waking up the server…" message
> while this happens.

> **License:** all rights reserved. This code was written for a hiring assessment. Anyone may view
> the code and use the live demo to evaluate the author's work (for example, as a portfolio piece).
> Any other use (production, internal tools or derivative work) requires the author's written
> permission. See [LICENSE](LICENSE).

## Screenshots

| Routes, checkpoints and the corridor heatmap | Wind forecast 18 h ahead |
|---|---|
| ![Dallas to Denver: 3 routes, the recommended one highlighted](docs/screenshots/overview.png) | ![Heatmap showing wind 18 hours ahead](docs/screenshots/heatmap-wind-18h.png) |

| Phone layout | Waking up the free server |
|---|---|
| <img src="docs/screenshots/mobile.png" alt="Phone layout" width="300"> | ![Waking up the server notice](docs/screenshots/waking-up.png) |

## What it does

1. **Plan a trip.** Type an origin and a destination (a city, an address or `lat,lon`), a departure
   time (now up to 48 h ahead), the cargo weight in pounds and how often to check the weather
   (every 10, 25 or 50 miles).
2. **Three route options.** The routes are drawn on the map in different colors. The recommended
   route is thicker and carries a "Recommended" label.
3. **Weather checkpoints.** Each route gets a checkpoint every N miles plus one at the destination.
   For each checkpoint the app estimates when the truck arrives there and looks up the forecast
   for that hour: wind, rain and snow. Each checkpoint is colored by risk (Low, Moderate, High,
   Severe, No Travel). Click one to see its mile, local arrival time, weather and the reason for
   its risk level.
4. **Route cards.** For each route: rank, status (Recommended / Alternative / Not recommended),
   distance, driving time, local arrival time, a bar with miles at each risk level, average risk
   and, for the top route, why it won.
5. **Weather heatmap.** A panel on the map shows the forecast for the whole area around the routes,
   from now to +48 h. You can drag a time slider or press play, and pick risk, wind, rain or snow.
   A band on the slider shows when the truck is on the road, and a 🚚 marker shows where the truck
   should be at the selected hour.
6. **Clear errors.** The app shows friendly messages for invalid input, unknown places, no routes
   found, every route crossing No Travel conditions, a weather or routing service being down, and
   a backend that is asleep or unreachable.

## Tech stack

| Part | Tools |
|---|---|
| Backend | Python 3.12, Django 5, Django REST Framework, `requests`, gunicorn |
| Frontend | React 19, TypeScript, Vite, Material UI, TanStack Query, MapLibre GL (through `react-map-gl`) |
| Tests and lint | pytest + pytest-django, ruff, Vitest, ESLint (typescript-eslint, react-hooks) |
| Hosting | Render (API), Vercel (frontend) |

## Architecture

```mermaid
flowchart LR
    subgraph Browser
        UI["React app<br/>form, route cards, map"]
    end
    subgraph Render["Render (Django REST API)"]
        Plan["POST /api/plan/prepare/<br/>POST /api/plan/assess/"]
        Heat["POST /api/heatmap/"]
        Cache[("In-memory cache<br/>prepared trips + corridors")]
    end
    UI -- "trip details, then relayed forecasts" --> Plan
    UI -- "plan_id + relayed forecasts" --> Heat
    UI -- "map tiles" --> OFM["OpenFreeMap"]
    UI -- "forecasts (URLs built by the API)" --> OM["Open-Meteo"]
    Plan -- "geocode + routes" --> Routing["OpenRouteService (truck profile)<br/>or OSRM + Nominatim"]
    Plan <--> Cache
    Heat <--> Cache
    Plan -. "fallback: server fetches the forecast" .-> OM
```

**Why the browser downloads the weather.** Open-Meteo's free quota is counted per IP address,
and free hosting shares outbound IPs between many apps. On Render, other apps used up the shared
IP's daily quota, so the API got HTTP 429. Now the API builds the exact Open-Meteo URLs, the
browser downloads them with the user's own IP, and sends the data back. The browser is only a
messenger: unit checks, risk and ranking all stay in the backend. If the browser can't reach
Open-Meteo, the frontend falls back to `POST /api/plan/`, where the server fetches the weather.

Backend modules (`backend/routing/`):

| Module | Job |
|---|---|
| `risk.py` | The rule table: wind/rain/snow thresholds, load rules, risk of one checkpoint. Pure functions. |
| `checkpoints.py` | Places checkpoints every N miles and estimates the arrival time at each one. |
| `recommend.py` | Per-route summary (miles per level, average risk) and ranking. |
| `services/routing_provider.py` | Geocoding and routes from ORS or OSRM, plus detour routes when fewer than 3 come back. |
| `services/weather.py` | Open-Meteo client: batched multi-location requests, unit checks, cache. Also builds the URLs the browser downloads and validates the forecasts it relays. |
| `planner.py` | Glues the steps together: `prepare_trip` (routes, checkpoints, ETAs) and `finish_trip` (weather, risk, ranking), used by both the browser and the server mode. |
| `corridor.py`, `heatmap.py` | Grid of points around the routes, and the 0-48 h forecast for it. |
| `views.py`, `serializers.py` | HTTP endpoints, input validation and error mapping. |

Frontend (`frontend/src/`): `api/` (types that mirror the backend JSON, fetch helpers, error
messages, `openMeteo.ts` for the browser weather download), `lib/` (pure, unit-tested helpers: validation, formatting, GeoJSON builders, heatmap
weights), `components/` (form, route cards, map, heatmap panel), `hooks/` (server wake-up check).

### Data flow

```mermaid
sequenceDiagram
    participant B as Browser
    participant A as Django API
    participant R as Routing provider
    participant W as Open-Meteo
    B->>A: GET /api/health/ (on page load, wakes the server)
    B->>A: POST /api/plan/prepare/ {origin, destination, departure, load, interval}
    A->>R: geocode origin and destination
    A->>R: route(s), with detours until there are 3
    A->>A: checkpoints every N miles + ETA at each one
    A->>A: store the trip and a corridor grid under plan_id
    A-->>B: plan_id + Open-Meteo URLs for the checkpoints
    B->>W: download those URLs (user's own IP and quota)
    B->>A: POST /api/plan/assess/ {plan_id, forecasts}
    A->>A: check the data, risk per checkpoint, summaries, ranking
    A-->>B: routes, checkpoints, recommendation, heatmap URLs
    B->>W: download hours 0-48 for up to 300 corridor points
    B->>A: POST /api/heatmap/ {plan_id, forecasts}
    A-->>B: wind / rain / snow / risk per hour and point (gzip)
```

The routes show up first. The heatmap loads right after in the background, so a slow heatmap
never delays the main answer.

## Run it locally

You need Python 3.12 and Node 20 or newer.

### Backend

```bash
cd backend
python -m venv .venv
# Windows: .venv\Scripts\activate      macOS/Linux: source .venv/bin/activate
pip install -r requirements-dev.txt    # runtime + test + lint tools
cp .env.example .env                   # then add ORS_API_KEY (optional, see below)
python manage.py runserver             # http://127.0.0.1:8000
```

Without `ORS_API_KEY` the app uses the public OSRM demo server and Nominatim. That works, but
OSRM uses a **car** profile. Get a free key at [openrouteservice.org](https://openrouteservice.org/dev/#/signup)
for truck routing.

### Frontend

Start the backend first.

```bash
cd frontend
npm install
cp .env.example .env    # VITE_API_URL=http://127.0.0.1:8000
npm run dev             # http://localhost:5173
```

The backend's `CORS_ALLOWED_ORIGINS` must include the frontend origin. The defaults are
`http://localhost:5173` and `http://127.0.0.1:5173`.

### Tests and lint

The tests never call real services. External HTTP is blocked in the test setup and faked.

```bash
cd backend
pytest                 # 139 tests: rules, checkpoints, ranking, providers, weather, API
ruff check .           # lint
ruff format --check .  # formatting

cd frontend
npm test               # 44 Vitest unit tests
npm run lint           # ESLint
npm run typecheck      # TypeScript
npm run build          # production build
```

### Environment variables

| Backend (`backend/.env`) | Meaning | Default |
|---|---|---|
| `DJANGO_SECRET_KEY` | Django secret. Required when `DJANGO_DEBUG=false`. | dev-only value |
| `DJANGO_DEBUG` | Debug mode. Must be `false` in production. | `true` |
| `DJANGO_ALLOWED_HOSTS` | Comma-separated host names. On Render, `RENDER_EXTERNAL_HOSTNAME` is added automatically. | `localhost,127.0.0.1` |
| `CORS_ALLOWED_ORIGINS` | Comma-separated frontend origins, without a trailing slash. | both local 5173 origins |
| `CORS_ALLOWED_ORIGIN_REGEXES` | Optional regexes, for example for Vercel preview URLs. | empty |
| `ROUTING_PROVIDER` | `ors` or `osrm`. | `ors` if a key is set, else `osrm` |
| `ORS_API_KEY` | OpenRouteService key. | empty |
| `NOMINATIM_USER_AGENT` | User agent for Nominatim (their usage policy asks for one). | app name |
| `WEATHER_CACHE_SECONDS` | How long forecasts stay cached. | `1800` |

| Frontend (`frontend/.env`) | Meaning |
|---|---|
| `VITE_API_URL` | Backend base URL, for example `https://your-api.onrender.com`. Read at **build** time. |

## APIs used and why

| Service | Used for | Why |
|---|---|---|
| [OpenRouteService](https://openrouteservice.org/) `driving-hgv` | Truck routes and geocoding | Free key, and it has a real heavy-goods-vehicle profile, so the routes and times fit trucks. |
| [OSRM demo server](https://project-osrm.org/) + [Nominatim](https://nominatim.org/) | Fallback routes and geocoding | No key needed, so the app runs right after cloning. Car profile only, rate-limited. |
| [Open-Meteo](https://open-meteo.com/) | Hourly wind, rain, showers and snowfall | Free, no key, global, hourly forecasts up to 16 days, and many locations per request (one request covers every checkpoint). |
| [OpenFreeMap](https://openfreemap.org/) | Base map tiles | Free vector tiles with no key and no usage limit, made for MapLibre. |

## Risk logic

Each checkpoint gets a level from its wind, rain and snow at the forecast hour closest to the
truck's arrival.

| Condition | Low | Moderate | High | Severe | No Travel |
|---|---|---|---|---|---|
| Wind | < 25 mph | 25–34 | 35–44 | 45–54 | ≥ 55 mph |
| Rain | < 0.10 in/h | 0.10–0.25 | 0.25–0.50 | 0.50–1.00 | > 1.00 |
| Snow | < 0.5 in/h | 0.5–1.0 | 1.0–2.0 | 2.0–3.0 | > 3.0 |

Load rules (wind is more dangerous for heavy trucks):
- wind ≥ 55 mph → No Travel for any load;
- wind 45–54 mph and load > 30,000 lb → No Travel;
- wind 35–44 mph and load > 40,000 lb → Severe.

The checkpoint's level is the **worst** of wind, rain and snow. The load rules can then raise it,
never lower it. The popup lists the causes (for example `wind`, `snow` or `wind+load`).

## Recommendation logic

Each checkpoint stands for the stretch of road that **ends** at it. That gives every route a count
of miles at each level and a mile-weighted average risk (Low = 0 … No Travel = 4).

Routes are ranked by:
1. fewest Severe miles;
2. then fewest High miles;
3. then lowest average risk;
4. then shortest driving time.

A route with any No Travel stretch is ranked last and marked "Not recommended". If every route has
one, no route is recommended and the app suggests a different departure time. The top card
explains the first rule that separated it from the runner-up, for example
"Fewest Severe miles (0 vs 50 mi)".

## Assumptions

**Risk rules**
- **Range edges:** the lower edge is included and the upper edge is not (rain 0.25 = High,
  wind 35 = High).
- **No Travel for rain and snow is strictly greater:** exactly 1.00 in/h of rain and 3.0 in/h of
  snow are Severe. No Travel for wind includes 55 mph.
- **Load rules use strict ">":** exactly 30,000 lb or 40,000 lb does not trigger them.
- `causes` lists the conditions at the final level. `wind+load` means a load rule decided it.

**Checkpoints and arrival times**
- Checkpoints sit at N, 2N, 3N… miles and at the destination, so the last stretch may be shorter.
  The origin itself is not sampled.
- Distance is measured along the route line (haversine between its points).
- **Arrival time** = departure + driving time to that point. The app uses the provider's per-step
  (ORS) or per-segment (OSRM) times, scaled to the route's total time. If those times look
  inconsistent, it falls back to time in proportion to distance.
- No rest stops, mandatory breaks (hours-of-service rules), traffic or weather slow-downs are added.
- Times are stored with a timezone and compared in UTC. Each checkpoint also shows its local time,
  using the timezone Open-Meteo reports for that place.

**Weather**
- The app uses the forecast hour **closest** to the arrival time.
- Open-Meteo reports rain and snow as the total of the previous hour. The app uses that total as
  the in/h rate.
- **Rain = Open-Meteo `rain` + `showers`.** Open-Meteo reports showers separately. `precipitation`
  is not used because it also counts melted snow.
- **Units are checked, not trusted.** The app asks for mph and inches, then reads the units of
  every response and converts if needed. Unknown units raise an error instead of giving a wrong
  risk. (Checked against the live API on 2026-12-13: snowfall comes back in inches when inches
  are requested.)
- **Who downloads the forecast:** the browser, from URLs the API builds (see Architecture). The
  API checks that the relayed data matches what it asked for: the number and order of locations,
  coordinates within 0.25° (Open-Meteo answers with its grid cell), every needed hour, known
  units and well-formed arrays. Anything else is rejected with HTTP 400. Relayed data only
  affects that user's own result and is never stored in the shared cache.
- The browser asks only for the hours the trip needs: from the previous hour up to the last
  checkpoint's arrival hour plus 2 hours (`forecast_hours`, `past_hours=1`). This works across
  timezones, so each checkpoint still gets its local timezone.
- In server mode (`POST /api/plan/` and the fallback), the API fetches 7 forecast days, so long
  trips still get a forecast, and caches them for 30 minutes per location (rounded to about
  1 km) and hour.

**Ranking**
- Values are rounded before they are compared (miles to 0.01, average risk to 4 decimals), so tiny
  float differences never decide a ranking. Exact ties keep the provider's order.

**Routes**
- The hosted ORS API returns alternative routes only for trips under 100 km
  ([ORS limits](https://giscience.github.io/openrouteservice/hosted-api-restrictions)). Its docs
  don't say whether that is road or straight-line distance, so the app asks for alternatives only
  under 100 km straight-line and retries without them if ORS refuses.
- When fewer than 3 different routes come back, the app forces extra ones: it routes through a
  point pushed sideways from the trip's midpoint by 15% of the straight-line distance (left, then
  right, then 30%). Routes within 1% of an existing one in distance and time are dropped as
  duplicates. These routes are tagged "Detour". They are real, drivable routes, but not always
  ones a dispatcher would pick.
- If a detour point can't be routed (for example, it falls in the sea), it is skipped, so a few
  trips get fewer than 3 routes. The UI says so.
- Geocoding uses the first match, so an ambiguous name like "Springfield" should include the state.

**Heatmap**
- It covers points within 40 km of any route, on an even grid of at most 300 points. Spacing
  starts at 8 km and grows until the grid fits (Dallas → Denver: about 280 points, 27 km apart).
- Hour 0 is the UTC hour when the trip was planned, and hours run 0 to 48. Hour 0 is fixed then,
  so it can't shift if the clock ticks over before the heatmap loads.
- Heatmap risk uses **the same cargo weight** as the trip, so a color means the same on the
  heatmap and on a checkpoint: the risk *this* truck would face there at that hour.
- A plan's corridor is kept for 1 hour. After that the heatmap asks you to plan the trip again.

## Performance notes

- **Routes first, heatmap after.** The plan response comes back as soon as the checkpoints are
  rated, and the heatmap grid stays on the server under a `plan_id`. The frontend loads the
  heatmap afterwards, so the routes never wait for ~300 extra forecasts and the browser never
  re-sends route geometry.
- **Batched weather calls.** Open-Meteo accepts many locations per request: checkpoints go in
  batches of 50 and the heatmap in batches of 100, downloaded in parallel. The browser then
  uploads only what the API needs. Measured for Dallas → Denver: about 56 KB for the checkpoints
  and 350 KB for the heatmap.
- **Small payloads.** Responses are gzip-compressed: the heatmap goes from about 200 KB to 21 KB.
- **Smooth slider.** The map data is loaded once per search, with every hour and variable stored
  in each point. Moving the slider only changes which value the heatmap layer reads: no new data,
  no requests, at most one map update per frame. Measured on a production build: 48 slider steps
  in about 0.5 s with no main-thread task over 50 ms.
- **Checkpoints are one map layer**, not hundreds of DOM markers.

## API reference

`GET /api/health/` → `{"status": "ok"}`. Used by Render's health check and the frontend's wake-up ping.

**Browser mode (what the frontend uses)**

1. `POST /api/plan/prepare/` with the same body as `/api/plan/` below. Returns
   `{"plan_id": "...", "weather_requests": ["https://api.open-meteo.com/v1/forecast?...", ...]}`.
2. The client downloads every URL and joins the locations, in order, into one list.
3. `POST /api/plan/assess/` with `{"plan_id": "...", "forecasts": [...]}`. Returns the same JSON as
   `/api/plan/`. 400 if the forecasts don't match the request, 404 if the plan expired (1 hour).
4. For the heatmap, download `heatmap_weather.requests` from the plan and send
   `{"plan_id": "...", "forecasts": [...]}` to `POST /api/heatmap/`.

**Server mode:** the API fetches the weather itself. Handy for `curl`, and the frontend's fallback.

`POST /api/plan/`

```bash
curl -X POST http://127.0.0.1:8000/api/plan/ \
  -H "Content-Type: application/json" \
  -d '{
    "origin": "Dallas, TX",
    "destination": "Denver, CO",
    "departure_time": "2026-12-14T08:00:00-06:00",
    "load_weight_lb": 35000,
    "interval_miles": 25
  }'
```

Validation errors return HTTP 400 with a message per field:
- `interval_miles` must be 10, 25 or 50;
- `load_weight_lb` must be greater than 0;
- `departure_time` must be ISO 8601 **with a timezone**, from now (15 minutes of tolerance) to 48 h ahead;
- origin and destination must differ. Unknown places return `{"detail": "Could not find ..."}`.

If a routing or weather service fails, the API returns HTTP 502 with a `detail`.

Response (shortened):

```jsonc
{
  "plan_id": "3f2a…",                       // pass to /api/heatmap/
  "origin": {"label": "...", "lat": 32.77, "lon": -96.79},
  "destination": {...},
  "provider": "ors",                        // or "osrm"
  "recommended_route_id": "route-2",        // null if every route has a No Travel stretch
  "recommendation_reason": "Fewest Severe miles (0 vs 50 mi).",
  "heatmap_weather": {"start_time": "...", "requests": ["https://api.open-meteo.com/..."]},
  "routes": [                               // sorted by rank
    {
      "id": "route-2", "rank": 1, "recommended": true, "not_recommended": false,
      "status": "Recommended",              // "Alternative" | "Not recommended"
      "source": "provider",                 // or "detour"
      "summary": "US 287, I 25",
      "distance_miles": 792.4, "duration_s": 46000, "arrival_time": "...",
      "max_risk_level": "Moderate", "average_risk": 0.21,
      "miles_by_level": {"Low": 640.2, "Moderate": 152.0, "High": 0, "Severe": 0, "No Travel": 0},
      "geometry": {"type": "LineString", "coordinates": [[-96.79, 32.77], ...]},
      "checkpoints": [
        {
          "index": 0, "lat": 33.05, "lon": -97.01, "mile": 25.0, "segment_miles": 25.0,
          "eta": "2026-12-14T14:31:00+00:00", "forecast_time": "2026-12-14T15:00:00+00:00",
          "timezone": "America/Chicago",
          "wind_mph": 12.3, "rain_in_per_hr": 0.0, "snow_in_per_hr": 0.0,
          "risk_level": "Low", "risk_score": 0, "causes": [], "load_rule_applied": false
        }
      ]
    }
  ]
}
```

`POST /api/heatmap/` with `{"plan_id": "..."}` (server fetches the weather) or
`{"plan_id": "...", "forecasts": [...]}` (relayed by the browser):

```jsonc
{
  "plan_id": "…", "start_time": "2026-12-14T08:00:00+00:00",   // hour 0 = current UTC hour
  "hours": 49, "spacing_km": 27.3, "radius_km": 40, "load_weight_lb": 35000,
  "points": [[33.0, -97.0], ...],          // [lat, lon], up to 300
  "wind": [[...one value per point...], ...],   // [hour][point], mph
  "rain": [[...]], "snow": [[...]],        // in/h
  "risk": [[0, 2, ...], ...]               // 0 Low … 4 No Travel
}
```

It returns 404 if the plan expired, 400 for a malformed id or relayed data that doesn't match,
and 502 if Open-Meteo fails in server mode.

## Deployment

### Backend on Render

The repo includes a [`render.yaml`](render.yaml) Blueprint.

1. In Render, choose **New → Blueprint** and pick this repository. It creates a free Python web
   service in the Ohio region with Root Directory `backend`, build
   `pip install -r requirements.txt`, start command `gunicorn config.wsgi:application ...` and
   health check `/api/health/`.
2. Fill in `ORS_API_KEY` (your OpenRouteService key) when Render asks for it. You can leave it
   empty and add it later under **Environment**; until then the API uses OSRM.
3. `CORS_ALLOWED_ORIGINS` is set in `render.yaml` to this project's Vercel URL. For your own
   deployment, change it there to your frontend's URL (no trailing slash).
4. `DJANGO_SECRET_KEY` is generated by Render. `DJANGO_DEBUG=false` and the allowed hosts are set
   by the Blueprint.
5. Open `https://<your-service>.onrender.com/api/health/` and check that it returns `{"status": "ok"}`.

Without the Blueprint, create a Web Service by hand with the same Root Directory, commands and
environment variables.

gunicorn runs **1 worker with 8 threads**. The forecast cache and the `plan_id` hand-off live in
process memory, so a second worker would not see the first one's plans.

### Frontend on Vercel

1. **Add New → Project**, import this repository, set **Root Directory** to `frontend`. Vercel
   detects Vite: build `npm run build`, output `dist`.
2. Add the environment variable `VITE_API_URL` = your Render URL, for example
   `https://your-service.onrender.com`.
3. Deploy. Then put the Vercel URL in Render's `CORS_ALLOWED_ORIGINS`. Render redeploys when you
   save an environment variable.

`VITE_API_URL` is baked in at build time, so redeploy the frontend after changing it. The app is a
single page with no client-side routes, so it needs no rewrite rules. To let Vercel preview
deployments call the API, set `CORS_ALLOWED_ORIGIN_REGEXES` on Render, for example
`^https://your-app-.*\.vercel\.app$`.

## Known limitations

- **Long trips get one route from ORS.** The other two are forced detours, which may be less
  realistic than a dispatcher's own alternatives.
- **The OSRM fallback uses a car profile**, so it ignores truck restrictions and gives car speeds.
- **Arrival times are simple:** no traffic, no rest breaks, no slower driving in bad weather.
- **Weather is sampled at points.** Bad weather between two checkpoints is missed. The 10-mile
  interval or the heatmap help here.
- **Hourly forecast resolution.** The app uses the closest hour, and forecasts 1–2 days out are
  uncertain.
- **Only wind, rain and snow** are rated. Ice, fog, visibility, extreme temperatures, official
  weather alerts and road closures are not.
- **In-memory state.** Plans and cached forecasts live in one process. They are lost when the free
  server sleeps or restarts (the heatmap then asks you to plan again), and the API can't run more
  than one worker or instance.
- **Free quotas.** Open-Meteo allows 10,000 location-calls a day **per IP**. A search uses about
  300 for the heatmap plus the checkpoints, so each user (each network) gets about 25 searches a
  day. ORS and the OSRM demo also have daily and per-minute limits.
- **Shared hosting IPs.** Render's free services share outbound IPs with many other apps, and
  those apps used up Open-Meteo's daily quota for the shared IP (HTTP 429), first in the Oregon
  region and then in Ohio. That is why the browser downloads the weather now. The server-mode
  fallback can still hit the 429; a paid Open-Meteo key would fix that. Nominatim (geocoding
  without an ORS key) also limits by IP, so set `ORS_API_KEY` in production.
- **Bigger uploads in browser mode.** The heatmap sends about 350 KB from the browser to the
  API. Compressing the upload would cut that if it ever matters on slow mobile networks.
- **Cold starts.** The first request after a quiet period can take up to a minute on Render's free plan.
- **No accounts or API rate limiting.** Fine for a demo, not for public production use.
- **Small screens:** the heatmap panel takes a large part of the short map.

## What I would improve with more time

- Use Redis for the cache and plan storage, so the API can run several workers and survive restarts.
- Suggest a better departure time ("leaving 3 hours later avoids the snow over Raton Pass").
- Add hours-of-service rest stops and weather-based speed reductions to the arrival times.
- Add ice, visibility and temperature, plus official alerts (for example, National Weather
  Service alerts in the US).
- Self-host ORS or use a commercial truck-routing API to get real alternatives for long trips.
- Simplify route lines before sending them. Dallas → Denver sends ~29,000 points (about 700 KB,
  or 210 KB gzipped); a few thousand would draw the same lines.
- Add place autocomplete and a choice between ambiguous matches.
- Add end-to-end browser tests and a CI pipeline that runs tests, lint and the build on every push.
- Make the heatmap panel collapsible on phones, and offer metric units.

### Adapting it to Colombia

The stack already works there: ORS, OSRM, Nominatim and Open-Meteo are global, and Colombian
cities geocode fine (try "Bogotá" → "Medellín"). What changes is the domain, not the architecture:

| Area | Now (US brief) | Colombia |
|---|---|---|
| Units | lb, mph, miles, in/h | tonnes, km/h, km, mm/h |
| Main hazards | wind, rain, snow | heavy rain (landslides, road closures) and mountain fog; no snow |
| Load rules | 30,000 / 40,000 lb | per vehicle type (a 3S3 tractor-trailer reaches ~52 t gross) |
| Rain thresholds | US-oriented | would trigger all the time in the tropics; need local calibration |
| Travel times | ORS `driving-hgv` | mountain passes (such as La Línea) make trucks far slower than cars |
| Extra data | none | IDEAM weather alerts, INVÍAS road status and closures |

The rules live in `routing/risk.py` (pure functions), units are converted where weather data
enters the app, and the routing provider is swappable. A "region profile" (units, thresholds,
hazards) could be chosen per request without touching checkpoints or ranking.
