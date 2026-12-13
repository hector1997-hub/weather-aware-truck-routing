import type { FieldErrors } from "../api/client";
import type { PlanRequest } from "../api/types";

export const MAX_DEPARTURE_HOURS = 48;
const PAST_TOLERANCE_MS = 15 * 60 * 1000; // same tolerance as the backend

export interface FormValues {
  origin: string;
  destination: string;
  departure: string; // datetime-local value, browser timezone
  loadWeightLb: string;
  intervalMiles: 10 | 25 | 50;
}

/** Validate the form; returns the request to send, or the errors to show. */
export function validateForm(
  values: FormValues,
  now: Date = new Date(),
): { request: PlanRequest; errors?: undefined } | { request?: undefined; errors: FieldErrors } {
  const errors: FieldErrors = {};
  const origin = values.origin.trim();
  const destination = values.destination.trim();

  if (!origin) errors.origin = "Enter where the trip starts.";
  if (!destination) errors.destination = "Enter where the trip ends.";
  if (origin && destination && origin.toLowerCase() === destination.toLowerCase()) {
    errors.destination = "Destination must be different from the origin.";
  }

  const departure = new Date(values.departure); // datetime-local is parsed as local time
  if (!values.departure || Number.isNaN(departure.getTime())) {
    errors.departure_time = "Pick a departure date and time.";
  } else if (departure.getTime() < now.getTime() - PAST_TOLERANCE_MS) {
    errors.departure_time = "Departure can't be in the past.";
  } else if (departure.getTime() > now.getTime() + MAX_DEPARTURE_HOURS * 3600 * 1000) {
    errors.departure_time = "Departure must be within the next 48 hours (forecast limit).";
  }

  const load = Number(values.loadWeightLb);
  if (values.loadWeightLb.trim() === "" || !Number.isFinite(load) || load <= 0) {
    errors.load_weight_lb = "Enter a cargo weight greater than 0 lb.";
  }

  if (Object.keys(errors).length) return { errors };
  return {
    request: {
      origin,
      destination,
      departure_time: departure.toISOString(),
      load_weight_lb: load,
      interval_miles: values.intervalMiles,
    },
  };
}
