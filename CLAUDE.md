# CLAUDE.md

Technical assessment for a Full Stack (React + Django) role: "Weather-Aware Truck Routing".
Total time budget is 16 h, so correctness and clarity come before extra features. Work proceeds in
phases; after each phase, stop, explain how to test it and wait for the user's OK.
The full brief is in `promt.md` (untracked; the user's file, don't commit or edit it).

## Layout
- `backend/`: Django 5 + DRF, Python 3.12. Project `config`, app `routing`.
  - `routing/risk.py`: pure risk rules (thresholds, load rules, `assess_checkpoint`).
  - `routing/checkpoints.py`: checkpoints every N miles plus ETA.
  - `routing/recommend.py`: per-route summary and ranking.
  - `routing/services/routing_provider.py`: `RoutingProvider` (ORS hgv / OSRM+Nominatim) and
    detour alternatives when fewer than 3 routes come back.
  - `routing/services/weather.py`: Open-Meteo multi-location client with per-hour cache.
  - `routing/planner.py`: orchestration. `routing/views.py`: `GET /api/health/`, `POST /api/plan/`,
    `POST /api/heatmap/`.
  - `routing/corridor.py`: grid of points within 40 km of the routes (≤ 300).
  - `routing/heatmap.py`: corridor stored per `plan_id` (cache) + 0-48 h series and risk arrays.
- `frontend/`: React 19 + Vite + TS, react-map-gl/maplibre, MUI, TanStack Query.
  - `src/api/`: types mirroring the backend JSON, `planTrip` + `toApiError` (DRF errors -> UI).
  - `src/lib/`: pure, unit-tested helpers (validation, formatting, GeoJSON builders, colors).
  - `src/components/`: `PlanForm`, `RouteCard` + `RiskBar`, `RouteMap` (GeoJSON layers, no DOM
    markers per point), `RiskLegend`, `WeatherHeatmap` (heatmap layer + slider panel; slider only
    swaps the `heatmap-weight` property key). `App.tsx` holds selection/hover state.
  - `src/hooks/useServerStatus.ts`: pings `/api/health/` on load; shows "Waking up the server…"
    when it is slow (Render free plan sleeps).
  - `src/lib/maplibreWorker.ts`: sets maplibre's worker URL (dev serves it as an untouched blob).

## Commands
- Backend (from `backend/`): install `pip install -r requirements-dev.txt` (runtime deps alone are
  in `requirements.txt`, which Render installs). Tests `.venv/Scripts/python -m pytest`, lint
  `.venv/Scripts/ruff check .` and `.venv/Scripts/ruff format --check .`, server
  `.venv/Scripts/python manage.py runserver`.
- Frontend (from `frontend/`): `npm run dev`, `npm test`, `npm run lint`, `npm run typecheck`,
  `npm run build`. TypeScript is pinned to 5.9 because typescript-eslint doesn't support 7 yet.
- Deploy: backend on Render via `render.yaml` (1 gunicorn worker: plans live in LocMemCache),
  frontend on Vercel (Root Directory `frontend`, `VITE_API_URL`). See README "Deployment".
- The user makes git commits themselves: propose `git add`/`git commit` commands, don't run them.

## Conventions
- Coordinates are `(lon, lat)` internally (GeoJSON order); the API exposes `lat`/`lon` keys.
- Datetimes are timezone-aware; the weather lookup works in UTC.
- Tests never hit the network: `conftest.py` blocks `requests.Session.request`; inject
  `FakeSession` or monkeypatch `views.get_provider` / `views.get_weather_client`.
- Secrets only in `backend/.env` (gitignored). Keep `.env.example` in sync with settings.
- Business-rule assumptions live in README "Assumptions"; update it when a rule changes.
- Type hints, small functions, no over-engineering. Small commits with clear messages.
