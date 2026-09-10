import { describe, it, expect, vi, beforeEach, afterEach } from "vitest";
import { render, screen } from "@testing-library/react";
import { PanelErrorBoundary } from "../components/common/PanelErrorBoundary";

/**
 * The point of this boundary is that a failure becomes *visible*. A panel that throws
 * used to render nothing, which is indistinguishable from a button that does not work -
 * and the only way to find out was devtools the user may not have open.
 */

function Boom({ message }: { message: string }): React.ReactElement {
  throw new Error(message);
}

describe("PanelErrorBoundary", () => {
  beforeEach(() => {
    // React logs the caught error itself; silence it so the test output stays readable.
    vi.spyOn(console, "error").mockImplementation(() => {});
  });

  afterEach(() => {
    vi.restoreAllMocks();
  });

  it("renders its children when nothing goes wrong", () => {
    render(
      <PanelErrorBoundary label="Panel failed">
        <p>panel content</p>
      </PanelErrorBoundary>,
    );

    expect(screen.getByText("panel content")).toBeInTheDocument();
  });

  it("shows the failure instead of rendering nothing", () => {
    render(
      <PanelErrorBoundary label="The activity dashboard could not open">
        <Boom message="lazy chunk failed to load" />
      </PanelErrorBoundary>,
    );

    expect(screen.getByRole("alert")).toBeInTheDocument();
    expect(screen.getByText("The activity dashboard could not open")).toBeInTheDocument();
    expect(screen.getByText("lazy chunk failed to load")).toBeInTheDocument();
  });

  it("uses a panel's own fallback when it provides one", () => {
    /* The dashboard swaps in a message that keeps the rest of the panel usable, rather
       than replacing the whole screen. */
    render(
      <PanelErrorBoundary label="ignored" fallback={(message) => <span>sphere down: {message}</span>}>
        <Boom message="no WebGL" />
      </PanelErrorBoundary>,
    );

    expect(screen.getByText(/sphere down: no WebGL/)).toBeInTheDocument();
  });

  it("keeps the error text, so a report can be made without opening devtools", () => {
    render(
      <PanelErrorBoundary label="Panel failed">
        <Boom message="Cannot read properties of undefined (reading 'status')" />
      </PanelErrorBoundary>,
    );

    expect(screen.getByText(/reading 'status'/)).toBeInTheDocument();
  });
});
