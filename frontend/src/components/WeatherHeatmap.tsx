import { memo, useEffect, useMemo, useRef, useState } from "react";
import { useQuery } from "@tanstack/react-query";
import { Layer, Marker, Source, type LayerProps } from "react-map-gl/maplibre";
import Alert from "@mui/material/Alert";
import Box from "@mui/material/Box";
import Button from "@mui/material/Button";
import IconButton from "@mui/material/IconButton";
import LinearProgress from "@mui/material/LinearProgress";
import Paper from "@mui/material/Paper";
import Slider from "@mui/material/Slider";
import Stack from "@mui/material/Stack";
import Switch from "@mui/material/Switch";
import ToggleButton from "@mui/material/ToggleButton";
import ToggleButtonGroup from "@mui/material/ToggleButtonGroup";
import Tooltip from "@mui/material/Tooltip";
import Typography from "@mui/material/Typography";

import { fetchHeatmap } from "../api/client";
import type { HeatmapWeather, RouteOption } from "../api/types";
import {
  HEAT_COLOR_STOPS,
  HEAT_VARIABLE_ORDER,
  HEAT_VARIABLES,
  HEATMAP_INTENSITY,
  heatmapGeoJSON,
  heatmapRadius,
  propertyKey,
  truckPosition,
  truckWindow,
  type HeatVariable,
} from "../lib/heatmap";

const PLAY_STEP_MS = 450;
const HEATMAP_LAYER = "weather-heatmap";
const BELOW_LAYER = "route-casing"; // keep the heatmap under the route lines

/** Returns `value`, but updates at most once per animation frame. */
function useFrameThrottled<T>(value: T): T {
  const [throttled, setThrottled] = useState(value);
  const frame = useRef(0);
  useEffect(() => {
    cancelAnimationFrame(frame.current);
    frame.current = requestAnimationFrame(() => setThrottled(value));
    return () => cancelAnimationFrame(frame.current);
  }, [value]);
  return throttled;
}

function formatHour(startIso: string, hour: number): string {
  const date = new Date(new Date(startIso).getTime() + hour * 3600 * 1000);
  return new Intl.DateTimeFormat("en-US", { weekday: "short", month: "short", day: "numeric", hour: "numeric" }).format(date);
}

const gradient = `linear-gradient(to right, ${HEAT_COLOR_STOPS.filter(([stop]) => stop >= 0.16)
  .map(([stop, color]) => `${color.replace(/,[\d.]+\)$/, ",1)")} ${((stop - 0.16) / 0.84) * 100}%`)
  .join(", ")})`;

const Legend = memo(function Legend({ variable }: { variable: HeatVariable }) {
  return (
    <Box>
      <Box sx={{ height: 8, borderRadius: 4, background: gradient }} />
      <Box sx={{ display: "flex", justifyContent: "space-between", mt: 0.25 }}>
        {HEAT_VARIABLES[variable].ticks.map((tick) => (
          <Typography key={tick} variant="caption" sx={{ fontSize: 10.5, color: "text.secondary" }}>
            {tick}
          </Typography>
        ))}
      </Box>
    </Box>
  );
});

interface Props {
  planId: string;
  weather?: HeatmapWeather; // Open-Meteo URLs the browser downloads
  departureIso: string;
  truckRoute: RouteOption | null; // route whose truck position/time window is shown
}

export function WeatherHeatmap({ planId, weather, departureIso, truckRoute }: Props) {
  const query = useQuery({
    queryKey: ["heatmap", planId],
    queryFn: () => fetchHeatmap(planId, weather),
    staleTime: Infinity, // loaded once per search; the slider never refetches
    retry: 1,
  });
  const data = query.data;

  const [hour, setHour] = useState(0);
  const [variable, setVariable] = useState<HeatVariable>("risk");
  const [visible, setVisible] = useState(true);
  const [playing, setPlaying] = useState(false);
  const mapHour = useFrameThrottled(hour);
  const maxHour = (data?.hours ?? 49) - 1;

  // Built once per response: every hour and variable is already inside each feature.
  const geojson = useMemo(() => (data ? heatmapGeoJSON(data) : null), [data]);
  const radius = useMemo(() => {
    if (!data?.points.length) return 20;
    const meanLat = data.points.reduce((sum, [lat]) => sum + lat, 0) / data.points.length;
    return heatmapRadius(data.spacing_km, meanLat);
  }, [data]);

  useEffect(() => {
    if (!playing) return;
    const id = window.setInterval(() => setHour((h) => (h >= maxHour ? 0 : h + 1)), PLAY_STEP_MS);
    return () => window.clearInterval(id);
  }, [playing, maxHour]);

  const layer = useMemo(
    () =>
      ({
        id: HEATMAP_LAYER,
        type: "heatmap",
        layout: { visibility: visible ? "visible" : "none" },
        paint: {
          // The only thing the slider changes: which precomputed property to read.
          "heatmap-weight": ["get", propertyKey(variable, mapHour)],
          "heatmap-intensity": HEATMAP_INTENSITY,
          "heatmap-radius": radius,
          "heatmap-color": ["interpolate", ["linear"], ["heatmap-density"], ...HEAT_COLOR_STOPS.flat()],
          "heatmap-opacity": 0.75,
        },
      }) as LayerProps,
    [variable, mapHour, radius, visible],
  );

  const window_ = data && truckRoute ? truckWindow(truckRoute, departureIso, data.start_time, maxHour) : null;
  const truckAt = data && truckRoute && visible ? truckPosition(truckRoute, departureIso, data.start_time, mapHour) : null;

  return (
    <>
      {geojson && (
        <Source id="weather" type="geojson" data={geojson}>
          <Layer {...layer} beforeId={BELOW_LAYER} />
        </Source>
      )}
      {truckAt && (
        <Marker longitude={truckAt[0]} latitude={truckAt[1]} anchor="center">
          <Box
            title="Estimated truck position at this hour"
            sx={{
              width: 28,
              height: 28,
              borderRadius: "50%",
              bgcolor: "#fff",
              boxShadow: 3,
              display: "grid",
              placeItems: "center",
              fontSize: 16,
              pointerEvents: "none",
            }}
          >
            🚚
          </Box>
        </Marker>
      )}

      <Paper
        elevation={3}
        sx={{
          position: "absolute",
          top: 12,
          left: 12,
          width: "min(380px, calc(100% - 72px))",
          p: 1.5,
          zIndex: 1,
        }}
      >
        <Stack direction="row" sx={{ alignItems: "center", justifyContent: "space-between" }}>
          <Typography variant="subtitle2" sx={{ fontWeight: 700 }}>
            Weather along the corridor
          </Typography>
          <Tooltip title={visible ? "Hide weather layer" : "Show weather layer"}>
            <Switch size="small" checked={visible} onChange={(_, v) => setVisible(v)} disabled={!data} />
          </Tooltip>
        </Stack>

        {query.isPending && (
          <Box sx={{ py: 1 }}>
            <Typography variant="caption" color="text.secondary">
              Loading 48 h forecast for the corridor…
            </Typography>
            <LinearProgress sx={{ mt: 0.5 }} />
          </Box>
        )}

        {query.isError && (
          <Alert
            severity="warning"
            sx={{ mt: 1, py: 0 }}
            action={
              <Button color="inherit" size="small" onClick={() => query.refetch()}>
                Retry
              </Button>
            }
          >
            {query.error.message}
          </Alert>
        )}

        {data && (
          <Box sx={{ opacity: visible ? 1 : 0.5, transition: "opacity 150ms" }}>
            <ToggleButtonGroup
              value={variable}
              exclusive
              size="small"
              fullWidth
              onChange={(_, v: HeatVariable | null) => v && setVariable(v)}
              sx={{ my: 1 }}
              aria-label="Weather variable"
            >
              {HEAT_VARIABLE_ORDER.map((v) => (
                <ToggleButton key={v} value={v} sx={{ py: 0.25, textTransform: "none" }}>
                  {HEAT_VARIABLES[v].label}
                </ToggleButton>
              ))}
            </ToggleButtonGroup>

            <Stack direction="row" spacing={1} sx={{ alignItems: "center" }}>
              <IconButton
                size="small"
                onClick={() => setPlaying((p) => !p)}
                aria-label={playing ? "Pause animation" : "Play animation"}
                sx={{ bgcolor: "primary.main", color: "#fff", width: 30, height: 30, "&:hover": { bgcolor: "primary.dark" } }}
              >
                <Box component="span" sx={{ fontSize: 13, lineHeight: 1 }}>
                  {playing ? "❚❚" : "▶"}
                </Box>
              </IconButton>
              <Box sx={{ flex: 1, minWidth: 0 }}>
                <Typography variant="body2" sx={{ fontWeight: 600, fontVariantNumeric: "tabular-nums" }} noWrap>
                  {formatHour(data.start_time, hour)}
                </Typography>
                <Typography variant="caption" color="text.secondary">
                  {hour === 0 ? "Now" : `+${hour} h`}
                  {window_ && hour >= window_[0] && hour <= window_[1] ? " · truck on the road" : ""}
                </Typography>
              </Box>
            </Stack>

            <Box sx={{ mt: 1 }}>
              <Box sx={{ position: "relative", height: 5 }}>
                {window_ && (
                  <Tooltip title="When the truck is expected to be driving this route">
                    <Box
                      sx={{
                        position: "absolute",
                        inset: 0,
                        left: `${(window_[0] / maxHour) * 100}%`,
                        width: `${Math.max(((window_[1] - window_[0]) / maxHour) * 100, 1)}%`,
                        borderRadius: 3,
                        bgcolor: "rgba(29,78,216,0.35)",
                      }}
                    />
                  </Tooltip>
                )}
              </Box>
              <Slider
                size="small"
                value={hour}
                min={0}
                max={maxHour}
                step={1}
                onChange={(_, v) => {
                  setPlaying(false);
                  setHour(v as number);
                }}
                marks={[0, 12, 24, 36, 48].filter((m) => m <= maxHour).map((m) => ({ value: m, label: m === 0 ? "Now" : `+${m}h` }))}
                aria-label="Forecast hour"
                sx={{ "& .MuiSlider-markLabel": { fontSize: 11 }, py: 1 }}
              />
            </Box>

            <Box sx={{ mt: 3 }}>
              <Legend variable={variable} />
            </Box>
          </Box>
        )}
      </Paper>
    </>
  );
}
