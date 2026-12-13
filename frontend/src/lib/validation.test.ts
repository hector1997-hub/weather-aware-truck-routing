import { describe, expect, it } from "vitest";

import { toDatetimeLocalValue } from "./format";
import { validateForm, type FormValues } from "./validation";

const NOW = new Date(2026, 11, 14, 10, 0); // local time
const valid: FormValues = {
  origin: " Dallas, TX ",
  destination: "Denver, CO",
  departure: toDatetimeLocalValue(new Date(2026, 11, 14, 12, 0)),
  loadWeightLb: "35000",
  intervalMiles: 25,
};

describe("validateForm", () => {
  it("builds the API request with a UTC ISO departure", () => {
    const { request } = validateForm(valid, NOW);
    expect(request).toEqual({
      origin: "Dallas, TX",
      destination: "Denver, CO",
      departure_time: new Date(2026, 11, 14, 12, 0).toISOString(),
      load_weight_lb: 35000,
      interval_miles: 25,
    });
  });

  it.each([
    [{ origin: "  " }, "origin"],
    [{ destination: "" }, "destination"],
    [{ destination: "dallas, tx" }, "destination"],
    [{ loadWeightLb: "0" }, "load_weight_lb"],
    [{ loadWeightLb: "-10" }, "load_weight_lb"],
    [{ loadWeightLb: "" }, "load_weight_lb"],
    [{ departure: "" }, "departure_time"],
    [{ departure: toDatetimeLocalValue(new Date(2026, 11, 14, 9, 0)) }, "departure_time"],
    [{ departure: toDatetimeLocalValue(new Date(2026, 11, 16, 10, 1)) }, "departure_time"],
  ] as const)("rejects %o", (override, field) => {
    const { errors } = validateForm({ ...valid, ...override }, NOW);
    expect(errors?.[field]).toBeTruthy();
  });

  it("accepts the 48 h edge and 'now'", () => {
    expect(validateForm({ ...valid, departure: toDatetimeLocalValue(new Date(2026, 11, 16, 10, 0)) }, NOW).errors).toBeUndefined();
    expect(validateForm({ ...valid, departure: toDatetimeLocalValue(NOW) }, NOW).errors).toBeUndefined();
  });
});
