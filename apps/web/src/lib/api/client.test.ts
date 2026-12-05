import { afterEach, describe, expect, it, vi } from "vitest";
import { nexusApi, NexusApiError } from "./client";

describe("nexusApi", () => {
  afterEach(() => {
    vi.restoreAllMocks();
  });

  it("parses backend error envelopes into NexusApiError", async () => {
    vi.stubGlobal(
      "fetch",
      vi.fn().mockResolvedValue({
        ok: false,
        status: 503,
        json: async () => ({
          error: {
            code: "telemetry_storage_unavailable",
            message: "ClickHouse is unreachable.",
          },
        }),
      }),
    );

    await expect(nexusApi.getTelemetryOverview(60)).rejects.toMatchObject({
      name: "NexusApiError",
      status: 503,
      code: "telemetry_storage_unavailable",
      message: "ClickHouse is unreachable.",
    });
  });

  it("passes query parameters cleanly for trace listing", async () => {
    const fetchMock = vi.fn().mockResolvedValue({
      ok: true,
      status: 200,
      json: async () => ({ window_minutes: 60, items: [], limit: 20, offset: 0 }),
    });
    vi.stubGlobal("fetch", fetchMock);

    await nexusApi.listTraces({
      windowMinutes: 30,
      serviceName: "nexus-demo-store",
      statusCode: "ERROR",
      limit: 10,
      offset: 0,
    });

    const calledUrl = fetchMock.mock.calls[0]?.[0] as string;
    expect(calledUrl).toContain("window_minutes=30");
    expect(calledUrl).toContain("service_name=nexus-demo-store");
    expect(calledUrl).toContain("status_code=ERROR");
    expect(calledUrl).toContain("limit=10");
  });
});

