# Weather-Aware Truck Routing

Helps a truck driver pick the safest route given the weather, cargo weight and travel time.
Given an origin, destination, departure time and load, it builds 3 route options, samples the
forecast every 10/25/50 miles **at the truck's estimated arrival time at each checkpoint**,
classifies the risk, and recommends a route.

- `backend/`: Django 5 + Django REST Framework (Python 3.12)
- `frontend/`: React (phase 2, not built yet)

## Running the backend

```bash
cd backend
python -m venv .venv
# Windows: .venv\Scripts\activate    macOS/Linux: source .venv/bin/activate
pip install -r requirements.txt
cp .env.example .env        # then set ORS_API_KEY (optional, see below)
python manage.py runserver  # http://127.0.0.1:8000
```

Tests (all external APIs are mocked, so no network is needed):

```bash
cd backend
pytest
```

### Routing provider

| `ROUTING_PROVIDER` | Routes | Geocoding | Key |
|---|---|---|---|
| `ors` (default when `ORS_API_KEY` is set) | OpenRouteService `driving-hgv` | ORS geocode | free key at openrouteservice.org |
| `osrm` (default without a key) | public OSRM demo server, `alternatives=3` | Nominatim | none |

The OSRM demo server uses a **car** profile (no truck restrictions) and is rate-limited. Use it
only as a fallback/demo.

## API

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

`origin`/`destination` also accept `"lat,lon"` (for example `"32.7767,-96.7970"`).

Validation (HTTP 400 with per-field messages):
- `interval_miles` must be 10, 25 or 50
- `load_weight_lb` > 0
- `departure_time` is ISO 8601 **with a timezone**, from now (15 min of tolerance) up to 48 h ahead
- origin ≠ destination; unknown places return `{"detail": "Could not find ..."}`

Upstream failures (routing/weather service down) return HTTP 502 with `detail`.

Response (abridged):

```jsonc
{
  "origin": {"label": "...", "lat": 32.77, "lon": -96.79},
  "destination": {...},
  "provider": "ors",
  "recommended_route_id": "route-2",        // null if every route has a No Travel tramo
  "routes": [                               // sorted by rank
    {
      "id": "route-2", "rank": 1, "recommended": true, "not_recommended": false,
      "status": "Recommended",              // "Alternative" | "Not recommended" (has a No Travel tramo)
      "source": "provider",                 // or "detour" (see below)
      "summary": "US 287, I 25",
      "distance_miles": 792.4, "duration_s": 46000, "arrival_time": "...",
      "max_risk_level": "Moderate", "average_risk": 0.21,
      "miles_by_level": {"Low": 640.2, "Moderate": 152.0, "High": 0, "Severe": 0, "No Travel": 0},
      "geometry": {"type": "LineString", "coordinates": [[lon, lat], ...]},
      "checkpoints": [
        {
          "index": 0, "lat": 33.05, "lon": -97.01, "mile": 25.0, "segment_miles": 25.0,
          "eta": "2026-12-14T14:31:00+00:00", "forecast_time": "2026-12-14T15:00:00+00:00",
          "wind_mph": 12.3, "rain_in_per_hr": 0.0, "snow_in_per_hr": 0.0,
          "risk_level": "Low", "risk_score": 0, "causes": [], "load_rule_applied": false
        }
      ]
    }
  ]
}
```

## Risk rules

| Condition | Low | Moderate | High | Severe | No Travel |
|---|---|---|---|---|---|
| Wind | <25 mph | 25–34 | 35–44 | 45–54 | ≥55 mph |
| Rain | <0.10 in/h | 0.10–0.25 | 0.25–0.50 | 0.50–1.00 | >1.00 |
| Snow | <0.5 in/h | 0.5–1.0 | 1.0–2.0 | 2.0–3.0 | >3.0 |

Load rules: wind ≥55 mph → No Travel for any load; wind 45–54 mph and load >30,000 lb → No Travel;
wind 35–44 mph and load >40,000 lb → Severe.

Ranking: (1) fewer Severe miles, (2) fewer High miles, (3) lower average risk, (4) shorter time.

## Assumptions

- **Boundaries:** lower bound inclusive, upper bound exclusive (rain 0.25 = High, wind 35 = High).
  For rain/snow "No Travel" is strictly greater (>1.00, >3.0), so exactly 1.00 in/h of rain and
  3.0 in/h of snow are Severe. Wind No Travel is inclusive (≥55).
- **Load rules use strict ">":** exactly 30,000 lb or 40,000 lb does not trigger them.
- **Checkpoint risk** = worst of wind/rain/snow, then raised by the load rules if they are stricter
  (they never lower it). `causes` lists the conditions at the final level; `"wind+load"` means the
  load rule decided it.
- **Numeric levels:** Low=0, Moderate=1, High=2, Severe=3, No Travel=4.
- **Checkpoint placement:** checkpoints at N, 2N, 3N… miles and at the destination (the last
  tramo may be shorter). Distance is cumulative haversine along the route geometry.
- **Miles per level:** each checkpoint represents the tramo that **ends** at it (`segment_miles`).
  The origin itself is not sampled.
- **Average risk** = mile-weighted mean of the numeric levels.
- **No Travel:** a route with any No Travel tramo is ranked last, flagged `not_recommended: true` and gets `status: "Not recommended"`.
  If every route has one, `recommended_route_id` is `null`.
- Values are rounded before comparing (miles to 0.01, average risk to 4 decimals) so float noise
  never breaks a tie. Full ties keep provider order.
- **ETA:** departure + travel time up to the checkpoint. The provider's per-step (ORS) or
  per-segment (OSRM annotations) durations are used when available, rescaled to the route's total
  duration; otherwise travel time is proportional to distance. No rest stops or HOS breaks.
- **Weather at the ETA:** the forecast hour nearest the ETA. Open-Meteo precipitation is the sum
  over the preceding hour, so it is used directly as an in/h rate.
- **Rain** = Open-Meteo `rain` + `showers` (it reports convective showers separately from `rain`;
  `precipitation` would also include snow water equivalent).
- **Snowfall units:** Open-Meteo documents snowfall in centimetres ("cm (inch)"), but the docs
  don't say whether `precipitation_unit=inch` applies to it. Checked against the live API
  (2026-12-13): with `precipitation_unit=inch`, `hourly_units.snowfall` is `"inch"` (and `"cm"`
  without it). The client still reads `hourly_units` from every response and converts cm/mm →
  inches (same for rain and wind), so a future change can't silently skew the snow risk.
  Unknown units fail loudly.
- **Departure window:** up to 48 h ahead as requested. The client fetches 7 forecast days, so long
  trips whose later checkpoints are beyond 48 h still get a forecast.
- **Weather cache:** Django local-memory cache, key = coordinates rounded to 2 decimals (~1 km) +
  UTC forecast hour, 30 min TTL (`WEATHER_CACHE_SECONDS`). One fetch stores every hour for that
  location. All checkpoints of all routes go in one batched multi-location request
  (up to 50 locations per request).

### Three route options

- The hosted ORS API limits "Distance (alternative & round trip)" to **100 km** and
  "Alternative route count" to **3**
  ([hosted API restrictions](https://giscience.github.io/openrouteservice/hosted-api-restrictions)).
  The docs don't say whether that is road or straight-line distance, nor what happens past it.
  The backend therefore asks for alternatives only when the straight-line distance is under
  100 km, and retries without them if ORS rejects the request. In practice almost every truck
  trip (Dallas → Denver is ~800 mi) gets **one** route from ORS, and the other two come from
  detours.
- ETAs use ORS per-step durations. The docs don't define what step `way_points` index, so the
  backend checks that they are contiguous indices into the route geometry; if not, it falls back
  to distance-proportional ETAs instead of guessing.
- **If the provider returns fewer than 3 distinct routes**, extra alternatives are forced by routing
  through a waypoint pushed sideways from the origin-destination midpoint by 15% of the
  straight-line distance (left, then right, then 30% left/right). Routes within 1% in distance
  and duration of an existing one are dropped as duplicates. These routes have `"source": "detour"`.
  They are real drivable routes but not necessarily ones a dispatcher would choose.
- If the waypoint cannot be routed (for example, it falls in the sea), that offset is skipped, so
  rarely fewer than 3 routes are returned.
