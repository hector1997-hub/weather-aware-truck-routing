/**
 * Free hosting (Render) puts the backend to sleep after ~15 idle minutes; the first request then
 * waits while it boots (often 30-60 s). We ping /api/health/ on load and tell the user if it is slow.
 */
export type ServerStatus = "checking" | "waking" | "ready" | "unreachable";

/** How long a health check may take before we tell the user the server is waking up. */
export const SLOW_SERVER_MS = 3000;

export function serverStatus(state: { ok: boolean; failed: boolean; slow: boolean }): ServerStatus {
  if (state.ok) return "ready";
  if (state.failed) return "unreachable";
  return state.slow ? "waking" : "checking";
}
