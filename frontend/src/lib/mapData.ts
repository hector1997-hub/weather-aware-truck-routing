import type { FeatureCollection, LineString, Point } from "geojson";

import type { RouteOption } from "../api/types";
import { RISK_COLORS, routeColor } from "./risk";

export interface RouteFeatureProps {
  id: string;
  color: string;
  recommended: boolean;
  active: boolean; // hovered or selected
  dimmed: boolean; // another route is active
}

export interface CheckpointFeatureProps {
  routeId: string;
  index: number;
  color: string;
  focus: boolean; // belongs to the route whose checkpoints are emphasized
}

/** Route lines; the active route is drawn last so it sits on top. */
export function routesGeoJSON(
  routes: RouteOption[],
  activeId: string | null,
): FeatureCollection<LineString, RouteFeatureProps> {
  const order = (r: RouteOption) => (r.id === activeId ? 2 : r.recommended ? 1 : 0);
  return {
    type: "FeatureCollection",
    features: [...routes]
      .sort((a, b) => order(a) - order(b))
      .map((route) => ({
        type: "Feature",
        geometry: route.geometry,
        properties: {
          id: route.id,
          color: routeColor(route.id),
          recommended: route.recommended,
          active: route.id === activeId,
          dimmed: activeId !== null && route.id !== activeId,
        },
      })),
  };
}

/** Checkpoint circles colored by risk; `focusId`'s checkpoints are drawn bigger and on top. */
export function checkpointsGeoJSON(
  routes: RouteOption[],
  focusId: string | null,
): FeatureCollection<Point, CheckpointFeatureProps> {
  const features = routes.flatMap((route) =>
    route.checkpoints.map((cp) => ({
      type: "Feature" as const,
      geometry: { type: "Point" as const, coordinates: [cp.lon, cp.lat] },
      properties: {
        routeId: route.id,
        index: cp.index,
        color: RISK_COLORS[cp.risk_level],
        focus: route.id === focusId,
      },
    })),
  );
  features.sort((a, b) => Number(a.properties.focus) - Number(b.properties.focus));
  return { type: "FeatureCollection", features };
}
