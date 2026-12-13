import { describe, expect, it } from "vitest";

import { toApiError } from "./client";

describe("toApiError", () => {
  it("maps DRF field errors", () => {
    const err = toApiError(400, { interval_miles: ["Must be one of 10, 25 or 50 miles."] });
    expect(err.fieldErrors.interval_miles).toBe("Must be one of 10, 25 or 50 miles.");
    expect(err.message).toBe("Please check the highlighted fields.");
  });

  it("uses the detail of a 400 (e.g. place not found)", () => {
    const err = toApiError(400, { detail: "Could not find a location for 'Atlantis'." });
    expect(err.message).toContain("Atlantis");
  });

  it("uses non-field errors as the message", () => {
    expect(toApiError(400, { non_field_errors: ["Origin and destination must be different."] }).message).toBe(
      "Origin and destination must be different.",
    );
  });

  it("explains upstream outages and keeps the technical detail", () => {
    const err = toApiError(502, { detail: "OSRM returned HTTP 503" });
    expect(err.message).toMatch(/not responding/);
    expect(err.detail).toBe("OSRM returned HTTP 503");
  });

  it("handles unexpected errors without a body", () => {
    expect(toApiError(500, undefined).message).toMatch(/HTTP 500/);
  });
});
