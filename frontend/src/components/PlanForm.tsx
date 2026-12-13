import { useState, type FormEvent } from "react";
import Box from "@mui/material/Box";
import Button from "@mui/material/Button";
import CircularProgress from "@mui/material/CircularProgress";
import Stack from "@mui/material/Stack";
import TextField from "@mui/material/TextField";
import ToggleButton from "@mui/material/ToggleButton";
import ToggleButtonGroup from "@mui/material/ToggleButtonGroup";
import Typography from "@mui/material/Typography";

import type { FieldErrors } from "../api/client";
import type { PlanRequest } from "../api/types";
import { toDatetimeLocalValue } from "../lib/format";
import { MAX_DEPARTURE_HOURS, validateForm, type FormValues } from "../lib/validation";

interface Props {
  loading: boolean;
  serverErrors: FieldErrors;
  onSubmit: (request: PlanRequest) => void;
}

const INTERVALS = [10, 25, 50] as const;

export function PlanForm({ loading, serverErrors, onSubmit }: Props) {
  const [values, setValues] = useState<FormValues>(() => ({
    origin: "",
    destination: "",
    departure: toDatetimeLocalValue(new Date()),
    loadWeightLb: "35000",
    intervalMiles: 25,
  }));
  const [errors, setErrors] = useState<FieldErrors>({});
  const shown: FieldErrors = { ...serverErrors, ...errors };

  const set = <K extends keyof FormValues>(key: K, value: FormValues[K]) => {
    setValues((v) => ({ ...v, [key]: value }));
    setErrors({});
  };

  const handleSubmit = (event: FormEvent) => {
    event.preventDefault();
    const result = validateForm(values);
    if (result.errors) {
      setErrors(result.errors);
      return;
    }
    setErrors({});
    onSubmit(result.request);
  };

  const now = new Date();
  const minDeparture = toDatetimeLocalValue(now);
  const maxDeparture = toDatetimeLocalValue(new Date(now.getTime() + MAX_DEPARTURE_HOURS * 3600 * 1000));

  return (
    <Box component="form" onSubmit={handleSubmit} noValidate>
      <Stack spacing={2}>
        <TextField
          label="Origin"
          placeholder="e.g. Dallas, TX"
          value={values.origin}
          onChange={(e) => set("origin", e.target.value)}
          error={!!shown.origin}
          helperText={shown.origin ?? "City, address or lat,lon"}
          disabled={loading}
          size="small"
          fullWidth
        />
        <TextField
          label="Destination"
          placeholder="e.g. Denver, CO"
          value={values.destination}
          onChange={(e) => set("destination", e.target.value)}
          error={!!shown.destination}
          helperText={shown.destination}
          disabled={loading}
          size="small"
          fullWidth
        />
        <TextField
          label="Departure"
          type="datetime-local"
          value={values.departure}
          onChange={(e) => set("departure", e.target.value)}
          error={!!shown.departure_time}
          helperText={shown.departure_time ?? "Your local time · up to 48 h ahead"}
          disabled={loading}
          size="small"
          fullWidth
          slotProps={{ inputLabel: { shrink: true }, htmlInput: { min: minDeparture, max: maxDeparture } }}
        />
        <TextField
          label="Cargo weight (lb)"
          type="number"
          value={values.loadWeightLb}
          onChange={(e) => set("loadWeightLb", e.target.value)}
          error={!!shown.load_weight_lb}
          helperText={shown.load_weight_lb}
          disabled={loading}
          size="small"
          fullWidth
          slotProps={{ htmlInput: { min: 1, step: 500 } }}
        />
        <Box>
          <Typography variant="caption" color="text.secondary" component="div" sx={{ mb: 0.5 }}>
            Weather checkpoint every
          </Typography>
          <ToggleButtonGroup
            value={values.intervalMiles}
            exclusive
            size="small"
            fullWidth
            disabled={loading}
            onChange={(_, value: 10 | 25 | 50 | null) => value && set("intervalMiles", value)}
            aria-label="Checkpoint interval"
          >
            {INTERVALS.map((miles) => (
              <ToggleButton key={miles} value={miles}>
                {miles} mi
              </ToggleButton>
            ))}
          </ToggleButtonGroup>
          {shown.interval_miles && (
            <Typography variant="caption" color="error">
              {shown.interval_miles}
            </Typography>
          )}
        </Box>
        <Button
          type="submit"
          variant="contained"
          size="large"
          disabled={loading}
          startIcon={loading ? <CircularProgress size={18} color="inherit" /> : undefined}
        >
          {loading ? "Checking routes and weather…" : "Plan route"}
        </Button>
      </Stack>
    </Box>
  );
}
