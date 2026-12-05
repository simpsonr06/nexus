import { fireEvent, render, screen } from "@testing-library/react";
import { describe, expect, it } from "vitest";
import type { TraceDetailResponse } from "@/lib/api/types";
import { TraceWaterfall } from "./trace-waterfall";

const SAMPLE_TRACE: TraceDetailResponse = {
  trace_id: "0123456789abcdef0123456789abcdef",
  span_count: 2,
  services: ["nexus-demo-store"],
  spans: [
    {
      trace_id: "0123456789abcdef0123456789abcdef",
      span_id: "span-root",
      parent_span_id: "",
      service_name: "nexus-demo-store",
      span_name: "POST /demo/orders",
      span_kind: "SPAN_KIND_SERVER",
      start_time: "2026-12-05T16:00:00Z",
      duration_ms: 12.5,
      status_code: "Unset",
      status_message: "",
      span_attributes: { "http.route": "/demo/orders" },
      resource_attributes: {},
    },
    {
      trace_id: "0123456789abcdef0123456789abcdef",
      span_id: "span-child",
      parent_span_id: "span-root",
      service_name: "nexus-demo-store",
      span_name: "db.insert.order",
      span_kind: "SPAN_KIND_INTERNAL",
      start_time: "2026-12-05T16:00:00.002Z",
      duration_ms: 4.2,
      status_code: "Unset",
      status_message: "",
      span_attributes: { "db.operation.name": "INSERT" },
      resource_attributes: {},
    },
  ],
};

describe("TraceWaterfall", () => {
  it("renders parent-child span hierarchy and updates span inspector on click", () => {
    render(<TraceWaterfall trace={SAMPLE_TRACE} />);

    expect(
      screen.getByText(/0123456789abcdef0123456789abcdef/),
    ).toBeInTheDocument();
    expect(screen.getByText("POST /demo/orders")).toBeInTheDocument();
    expect(screen.getByText("db.insert.order")).toBeInTheDocument();

    fireEvent.click(screen.getByText("db.insert.order"));
    expect(screen.getByText("db.operation.name")).toBeInTheDocument();
    expect(screen.getByText("INSERT")).toBeInTheDocument();
  });
});

