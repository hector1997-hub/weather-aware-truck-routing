import { describe, expect, it } from "vitest";

import { formatDuration, formatLocalDateTime, formatMiles, toDatetimeLocalValue } from "./format";

describe("format", () => {
  it("formats durations", () => {
    expect(formatDuration(45 * 60)).toBe("45m");
    expect(formatDuration(14 * 3600 + 5 * 60)).toBe("14h 05m");
  });

  it("formats miles", () => {
    expect(formatMiles(880.24)).toBe("880 mi");
    expect(formatMiles(2.46)).toBe("2.5 mi");
    expect(formatMiles(1234.5)).toBe("1,235 mi");
  });

  it("shows times in the checkpoint's own timezone", () => {
    const iso = "2026-12-14T13:00:00+00:00";
    expect(formatLocalDateTime(iso, "America/Denver")).toBe("Dec 14, 6:00 AM MST");
    expect(formatLocalDateTime(iso, "America/Chicago")).toBe("Dec 14, 7:00 AM CST");
  });

  it("builds datetime-local values", () => {
    expect(toDatetimeLocalValue(new Date(2026, 0, 5, 7, 3))).toBe("2026-01-05T07:03");
  });
});
