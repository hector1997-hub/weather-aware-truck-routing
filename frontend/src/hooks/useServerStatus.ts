import { useEffect, useState } from "react";
import { useQuery } from "@tanstack/react-query";

import { checkHealth } from "../api/client";
import { SLOW_SERVER_MS, serverStatus, type ServerStatus } from "../lib/serverStatus";

/** Pings the backend once on load (retrying while it boots) and reports whether it is awake. */
export function useServerStatus(): ServerStatus {
  const health = useQuery({
    queryKey: ["health"],
    queryFn: checkHealth,
    staleTime: Infinity,
    retry: 6,
    retryDelay: 5000,
    refetchOnWindowFocus: false,
  });
  const [slow, setSlow] = useState(false);

  useEffect(() => {
    const timer = window.setTimeout(() => setSlow(true), SLOW_SERVER_MS);
    return () => window.clearTimeout(timer);
  }, []);

  return serverStatus({ ok: health.isSuccess, failed: health.isError, slow });
}
