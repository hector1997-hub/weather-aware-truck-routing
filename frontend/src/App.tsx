import { useState } from "react";
import { useMutation } from "@tanstack/react-query";
import Alert from "@mui/material/Alert";
import Box from "@mui/material/Box";
import Divider from "@mui/material/Divider";
import LinearProgress from "@mui/material/LinearProgress";
import Stack from "@mui/material/Stack";
import Typography from "@mui/material/Typography";

import { ApiError, planTrip } from "./api/client";
import type { PlanRequest, PlanResponse } from "./api/types";
import { PlanForm } from "./components/PlanForm";
import { RouteCard } from "./components/RouteCard";
import { RouteMap } from "./components/RouteMap";
import { useServerStatus } from "./hooks/useServerStatus";
import type { ServerStatus } from "./lib/serverStatus";

function ServerStatusNotice({ status }: { status: ServerStatus }) {
  if (status === "waking") {
    return (
      <Alert severity="info" sx={{ mb: 1.5 }}>
        Waking up the server… It runs on a free plan that sleeps when idle, so the first request can take up
        to a minute. You can fill in the form meanwhile.
      </Alert>
    );
  }
  if (status === "unreachable") {
    return (
      <Alert severity="warning" sx={{ mb: 1.5 }}>
        The planning server is not answering yet. Try planning a trip anyway, or reload the page in a minute.
      </Alert>
    );
  }
  return null;
}

function Results({
  plan,
  activeRouteId,
  onHover,
  onSelect,
}: {
  plan: PlanResponse;
  activeRouteId: string | null;
  onHover: (id: string | null) => void;
  onSelect: (id: string) => void;
}) {
  if (plan.routes.length === 0) {
    return <Alert severity="info">No routes were found between these places. Try nearby cities.</Alert>;
  }
  return (
    <Stack spacing={1.5}>
      {plan.recommended_route_id === null && (
        <Alert severity="error">
          Every route crosses No Travel conditions at the expected arrival times. Consider a different departure time.
        </Alert>
      )}
      {plan.routes.length < 3 && (
        <Alert severity="info">Only {plan.routes.length} distinct route(s) could be found for this trip.</Alert>
      )}
      <Typography variant="caption" color="text.secondary">
        {plan.origin.label} → {plan.destination.label}
      </Typography>
      {plan.routes.map((route) => (
        <RouteCard
          key={route.id}
          route={route}
          reason={plan.recommendation_reason}
          active={route.id === activeRouteId}
          onHover={onHover}
          onSelect={onSelect}
        />
      ))}
      {plan.provider === "osrm" && (
        <Typography variant="caption" color="text.secondary">
          Routes from the public OSRM demo (car profile). Configure an OpenRouteService key for truck routing.
        </Typography>
      )}
    </Stack>
  );
}

export default function App() {
  const [selectedRouteId, setSelectedRouteId] = useState<string | null>(null);
  const [hoveredRouteId, setHoveredRouteId] = useState<string | null>(null);
  const serverStatus = useServerStatus();

  const mutation = useMutation<PlanResponse, Error, PlanRequest>({
    mutationFn: planTrip,
    onMutate: () => {
      setSelectedRouteId(null);
      setHoveredRouteId(null);
    },
  });
  const plan = mutation.data ?? null;
  const error = mutation.error;
  const apiError = error instanceof ApiError ? error : null;
  const activeRouteId = hoveredRouteId ?? selectedRouteId;

  const toggleSelected = (id: string) => setSelectedRouteId((current) => (current === id ? null : id));

  return (
    <Box sx={{ display: "flex", flexDirection: { xs: "column", md: "row" }, height: { md: "100vh" } }}>
      <Box
        component="aside"
        sx={{
          width: { xs: "100%", md: 400 },
          flexShrink: 0,
          overflowY: { md: "auto" },
          borderRight: { md: 1 },
          borderColor: { md: "divider" },
          bgcolor: "background.paper",
          order: { xs: 2, md: 1 },
        }}
      >
        <Box sx={{ p: 2.5 }}>
          <Typography variant="h6" component="h1" sx={{ fontWeight: 700, lineHeight: 1.2 }}>
            Weather-Aware Truck Routing
          </Typography>
          <Typography variant="body2" color="text.secondary" sx={{ mb: 2.5 }}>
            Compare routes by the weather the truck will meet at each checkpoint, at its expected arrival time.
          </Typography>
          <PlanForm
            loading={mutation.isPending}
            serverErrors={apiError?.fieldErrors ?? {}}
            onSubmit={(request) => mutation.mutate(request)}
          />
        </Box>
        <Divider />
        <Box sx={{ p: 2.5 }} aria-live="polite">
          {!plan && !error && <ServerStatusNotice status={serverStatus} />}
          {error && (
            <Alert severity="error" sx={{ mb: 1.5 }}>
              {error.message}
              {apiError?.detail && (
                <Typography variant="caption" component="div" sx={{ mt: 0.5, opacity: 0.8 }}>
                  {apiError.detail}
                </Typography>
              )}
            </Alert>
          )}
          {mutation.isPending && (
            <Typography variant="body2" color="text.secondary">
              {serverStatus === "ready"
                ? "Getting routes and the forecast for every checkpoint…"
                : "Waking up the server, then getting routes and the forecast for every checkpoint…"}
            </Typography>
          )}
          {!mutation.isPending && plan && (
            <Results
              plan={plan}
              activeRouteId={activeRouteId}
              onHover={setHoveredRouteId}
              onSelect={toggleSelected}
            />
          )}
          {!mutation.isPending && !plan && !error && (
            <Typography variant="body2" color="text.secondary">
              Enter a trip to see up to 3 route options ranked by weather risk and time.
            </Typography>
          )}
        </Box>
      </Box>
      <Box
        component="main"
        sx={{ position: "relative", flex: { md: 1 }, height: { xs: "55vh", md: "auto" }, order: { xs: 1, md: 2 } }}
      >
        {mutation.isPending && <LinearProgress sx={{ position: "absolute", top: 0, left: 0, right: 0, zIndex: 2 }} />}
        <RouteMap plan={mutation.isPending ? null : plan} activeRouteId={activeRouteId} onSelectRoute={toggleSelected} />
      </Box>
    </Box>
  );
}
