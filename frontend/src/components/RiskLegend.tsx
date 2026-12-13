import Box from "@mui/material/Box";
import Paper from "@mui/material/Paper";
import Typography from "@mui/material/Typography";

import { RISK_COLORS, RISK_LEVELS } from "../lib/risk";

export function RiskLegend() {
  return (
    // Hidden on small screens: the map is short there and the weather panel already shows the risk colors.
    <Paper
      elevation={2}
      sx={{ display: { xs: "none", md: "block" }, position: "absolute", left: 12, bottom: 32, px: 1.5, py: 1, opacity: 0.95 }}
    >
      <Typography variant="caption" sx={{ fontWeight: 700 }} component="div">
        Checkpoint risk
      </Typography>
      {RISK_LEVELS.map((level) => (
        <Box key={level} sx={{ display: "flex", alignItems: "center", gap: 1 }}>
          <Box
            sx={{ width: 12, height: 12, borderRadius: "50%", bgcolor: RISK_COLORS[level], border: "1.5px solid white", boxShadow: 1 }}
          />
          <Typography variant="caption">{level}</Typography>
        </Box>
      ))}
    </Paper>
  );
}
