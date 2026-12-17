import { useEffect, useMemo, useRef, useState } from "react";
import Map, {
  Layer,
  Marker,
  NavigationControl,
  Popup,
  ScaleControl,
  Source,
  type LayerProps,
  type MapLayerMouseEvent,
  type MapRef,
} from "react-map-gl/maplibre";
import "maplibre-gl/dist/maplibre-gl.css";
import Box from "@mui/material/Box";
import Typography from "@mui/material/Typography";

import type { Checkpoint, PlanResponse } from "../api/types";
import { formatLocalDateTime, formatMiles } from "../lib/format";
import { maplibregl } from "../lib/maplibreWorker";
import { routesBounds } from "../lib/geo";
import { checkpointsGeoJSON, routesGeoJSON } from "../lib/mapData";
import { describeCauses, RISK_COLORS } from "../lib/risk";
import { RiskLegend } from "./RiskLegend";
import { WeatherHeatmap } from "./WeatherHeatmap";

const MAP_STYLE = "https://tiles.openfreemap.org/styles/positron";
const INITIAL_VIEW = { longitude: -98.5, latitude: 39.5, zoom: 3.4 };
const ROUTE_LAYER = "route-line";
const CHECKPOINT_LAYER = "checkpoint-circles";

const routeCasing: LayerProps = {
  id: "route-casing",
  type: "line",
  layout: { "line-join": "round", "line-cap": "round" },
  paint: {
    "line-color": "#ffffff",
    "line-width": ["case", ["get", "active"], 12, ["get", "recommended"], 10, 7],
    "line-opacity": ["case", ["get", "dimmed"], 0.3, 0.9],
  },
};

const routeLine: LayerProps = {
  id: ROUTE_LAYER,
  type: "line",
  layout: { "line-join": "round", "line-cap": "round" },
  paint: {
    "line-color": ["get", "color"],
    "line-width": ["case", ["get", "active"], 8, ["get", "recommended"], 6.5, 4],
    "line-opacity": ["case", ["get", "dimmed"], 0.35, 1],
  },
};

const checkpointCircles: LayerProps = {
  id: CHECKPOINT_LAYER,
  type: "circle",
  paint: {
    "circle-color": ["get", "color"],
    "circle-radius": ["interpolate", ["linear"], ["zoom"], 4, ["case", ["get", "focus"], 4.5, 2.5], 9, ["case", ["get", "focus"], 8, 5]],
    "circle-stroke-color": "#ffffff",
    "circle-stroke-width": ["case", ["get", "focus"], 1.5, 0.75],
    "circle-opacity": ["case", ["get", "focus"], 1, 0.55],
    "circle-stroke-opacity": ["case", ["get", "focus"], 1, 0.55],
  },
};

interface Props {
  plan: PlanResponse | null;
  activeRouteId: string | null; // hovered or selected route
  onSelectRoute: (routeId: string) => void;
}

function CheckpointDetails({ checkpoint, routeRank }: { checkpoint: Checkpoint; routeRank: number }) {
  const rows: [string, string][] = [
    ["ETA", formatLocalDateTime(checkpoint.eta, checkpoint.timezone)],
    ["Wind", `${checkpoint.wind_mph.toFixed(1)} mph`],
    ["Rain", `${checkpoint.rain_in_per_hr.toFixed(2)} in/h`],
    ["Snow", `${checkpoint.snow_in_per_hr.toFixed(2)} in/h`],
    ["Cause", describeCauses(checkpoint.causes)],
  ];
  return (
    <Box sx={{ minWidth: 200 }}>
      <Typography variant="subtitle2" sx={{ fontWeight: 700 }}>
        Route #{routeRank} · mile {formatMiles(checkpoint.mile).replace(" mi", "")}
      </Typography>
      <Box
        sx={{
          display: "inline-block",
          my: 0.5,
          px: 1,
          borderRadius: 1,
          color: "#fff",
          fontSize: 12,
          fontWeight: 700,
          bgcolor: RISK_COLORS[checkpoint.risk_level],
        }}
      >
        {checkpoint.risk_level}
      </Box>
      {rows.map(([label, value]) => (
        <Typography key={label} variant="body2" sx={{ display: "flex", justifyContent: "space-between", gap: 2 }}>
          <span style={{ color: "#64748b" }}>{label}</span>
          <span>{value}</span>
        </Typography>
      ))}
      {checkpoint.load_rule_applied && (
        <Typography variant="caption" color="error" component="div" sx={{ mt: 0.5 }}>
          Raised by the cargo-weight wind rule.
        </Typography>
      )}
    </Box>
  );
}

export function RouteMap({ plan, activeRouteId, onSelectRoute }: Props) {
  const mapRef = useRef<MapRef>(null);
  const [loaded, setLoaded] = useState(false);
  // The popup remembers its plan, so a new plan hides it without resetting state in an effect.
  const [popup, setPopup] = useState<{ planId: string; routeId: string; index: number } | null>(null);
  const [cursor, setCursor] = useState<string>("");

  const routes = useMemo(() => plan?.routes ?? [], [plan]);
  const focusId = activeRouteId ?? plan?.recommended_route_id ?? routes[0]?.id ?? null;
  const routeData = useMemo(() => routesGeoJSON(routes, activeRouteId), [routes, activeRouteId]);
  const checkpointData = useMemo(() => checkpointsGeoJSON(routes, focusId), [routes, focusId]);

  useEffect(() => {
    const bounds = routesBounds(routes);
    const map = mapRef.current;
    if (!loaded || !bounds || !map) return;
    // Leave room for the weather panel (top-left) when the map is wide enough to have it beside the routes.
    const wide = map.getContainer().clientWidth >= 900;
    const padding = wide ? { top: 60, bottom: 70, left: 420, right: 70 } : { top: 250, bottom: 30, left: 30, right: 30 };
    map.fitBounds(bounds, { padding, duration: 900 });
  }, [routes, loaded]);

  // One DOM marker for the label is fine; checkpoints stay in a GeoJSON layer for performance.
  const recommended = routes.find((r) => r.recommended);
  const labelAt = recommended?.geometry.coordinates[Math.floor(recommended.geometry.coordinates.length / 2)];

  const openPopup = popup && popup.planId === plan?.plan_id ? popup : null;
  const popupRoute = openPopup ? routes.find((r) => r.id === openPopup.routeId) : undefined;
  const popupCheckpoint = openPopup ? popupRoute?.checkpoints[openPopup.index] : undefined;

  const handleClick = (event: MapLayerMouseEvent) => {
    const feature = event.features?.[0];
    if (!feature) return setPopup(null);
    const props = feature.properties as Record<string, unknown>;
    if (feature.layer.id === CHECKPOINT_LAYER) {
      if (plan) setPopup({ planId: plan.plan_id, routeId: String(props.routeId), index: Number(props.index) });
    } else if (feature.layer.id === ROUTE_LAYER) {
      onSelectRoute(String(props.id));
    }
  };

  return (
    <Box sx={{ position: "absolute", inset: 0 }}>
      <Map
        ref={mapRef}
        mapLib={maplibregl}
        initialViewState={INITIAL_VIEW}
        mapStyle={MAP_STYLE}
        style={{ width: "100%", height: "100%" }}
        interactiveLayerIds={[CHECKPOINT_LAYER, ROUTE_LAYER]}
        cursor={cursor}
        onLoad={() => setLoaded(true)}
        onClick={handleClick}
        onMouseEnter={() => setCursor("pointer")}
        onMouseLeave={() => setCursor("")}
      >
        <NavigationControl position="top-right" showCompass={false} />
        <ScaleControl position="bottom-right" unit="imperial" />
        <Source id="routes" type="geojson" data={routeData}>
          <Layer {...routeCasing} />
          <Layer {...routeLine} />
        </Source>
        <Source id="checkpoints" type="geojson" data={checkpointData}>
          <Layer {...checkpointCircles} />
        </Source>
        {plan && (
          <WeatherHeatmap
            key={plan.plan_id}
            planId={plan.plan_id}
            weather={plan.heatmap_weather}
            departureIso={plan.departure_time}
            truckRoute={routes.find((r) => r.id === focusId) ?? null}
          />
        )}
        {labelAt && (
          <Marker longitude={labelAt[0]} latitude={labelAt[1]} anchor="bottom" offset={[0, -8]}>
            <Box
              sx={{
                px: 1,
                py: 0.25,
                borderRadius: 1,
                bgcolor: "success.main",
                color: "#fff",
                fontSize: 12,
                fontWeight: 700,
                boxShadow: 2,
                pointerEvents: "none",
              }}
            >
              Recommended
            </Box>
          </Marker>
        )}
        {popupCheckpoint && popupRoute && (
          <Popup
            longitude={popupCheckpoint.lon}
            latitude={popupCheckpoint.lat}
            onClose={() => setPopup(null)}
            closeOnClick={false}
            maxWidth="280px"
          >
            <CheckpointDetails checkpoint={popupCheckpoint} routeRank={popupRoute.rank} />
          </Popup>
        )}
      </Map>
      <RiskLegend />
    </Box>
  );
}
