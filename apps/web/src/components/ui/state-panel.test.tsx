import { fireEvent, render, screen } from "@testing-library/react";
import { describe, expect, it, vi } from "vitest";
import { StatePanel } from "./state-panel";

describe("StatePanel", () => {
  it("renders unavailable state and triggers retry", () => {
    const onRetry = vi.fn();
    render(
      <StatePanel
        kind="unavailable"
        title="Storage unavailable"
        description="ClickHouse is unreachable."
        onRetry={onRetry}
      />,
    );

    expect(screen.getByRole("alert")).toBeInTheDocument();
    expect(screen.getByText("Storage unavailable")).toBeInTheDocument();
    fireEvent.click(screen.getByRole("button", { name: "Retry" }));
    expect(onRetry).toHaveBeenCalledTimes(1);
  });

  it("renders loading and empty states", () => {
    const { rerender } = render(
      <StatePanel
        kind="loading"
        title="Loading traces"
        description="Please wait..."
      />,
    );
    expect(screen.getByRole("status")).toBeInTheDocument();

    rerender(
      <StatePanel
        kind="empty"
        title="No traces"
        description="Nothing recorded."
      />,
    );
    expect(screen.getByText("No traces")).toBeInTheDocument();
  });
});

