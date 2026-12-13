import Box from "@mui/material/Box";
import Tooltip from "@mui/material/Tooltip";

import type { RiskLevel } from "../api/types";
import { formatMiles } from "../lib/format";
import { RISK_COLORS, RISK_LEVELS } from "../lib/risk";

/** Small stacked bar: share of the route's miles at each risk level. */
export function RiskBar({ milesByLevel }: { milesByLevel: Record<RiskLevel, number> }) {
  const total = RISK_LEVELS.reduce((sum, level) => sum + (milesByLevel[level] ?? 0), 0);
  const label = RISK_LEVELS.filter((l) => milesByLevel[l] > 0)
    .map((l) => `${l}: ${formatMiles(milesByLevel[l])}`)
    .join(", ");

  return (
    <Box
      role="img"
      aria-label={`Miles by risk level. ${label}`}
      sx={{ display: "flex", height: 10, borderRadius: 5, overflow: "hidden", bgcolor: "grey.200" }}
    >
      {total > 0 &&
        RISK_LEVELS.filter((level) => milesByLevel[level] > 0).map((level) => (
          <Tooltip key={level} title={`${level}: ${formatMiles(milesByLevel[level])}`} arrow>
            <Box sx={{ width: `${(milesByLevel[level] / total) * 100}%`, bgcolor: RISK_COLORS[level] }} />
          </Tooltip>
        ))}
    </Box>
  );
}
