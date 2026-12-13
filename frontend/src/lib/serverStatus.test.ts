import { describe, expect, it } from "vitest";

import { serverStatus } from "./serverStatus";

describe("serverStatus", () => {
  it("is checking while a fast request is pending", () => {
    expect(serverStatus({ ok: false, failed: false, slow: false })).toBe("checking");
  });

  it("is waking once the check has been slow", () => {
    expect(serverStatus({ ok: false, failed: false, slow: true })).toBe("waking");
  });

  it("is ready as soon as the server answers, even after being slow", () => {
    expect(serverStatus({ ok: true, failed: false, slow: true })).toBe("ready");
  });

  it("is unreachable when every retry failed", () => {
    expect(serverStatus({ ok: false, failed: true, slow: true })).toBe("unreachable");
  });
});
