import React from "react";

interface Props {
  /** Shown above the error text, e.g. "The activity sphere could not start". */
  label: string;
  children: React.ReactNode;
  /** Rendered instead of the default message, when a panel wants its own fallback. */
  fallback?: (message: string) => React.ReactNode;
}

interface State {
  message: string | null;
}

/**
 * Catches render and lazy-import failures inside one panel.
 *
 * Without this, a panel that throws takes its whole subtree with it and the user sees
 * nothing at all - a button that appears to do nothing, with the actual reason only
 * visible in devtools they may not have open. Anything that fails here says so on screen
 * instead, which is the difference between "it's broken" and a report someone can act on.
 *
 * Deliberately scoped per panel rather than wrapped around the app: a failing dashboard
 * should not be able to take the chat down with it.
 */
export class PanelErrorBoundary extends React.Component<Props, State> {
  state: State = { message: null };

  static getDerivedStateFromError(error: unknown): State {
    return { message: error instanceof Error ? error.message : String(error) };
  }

  componentDidCatch(error: unknown, info: React.ErrorInfo): void {
    // Still logged, for the case where devtools *are* open and the stack is wanted.
    console.error("Panel failed to render:", error, info.componentStack);
  }

  render() {
    if (this.state.message === null) {
      return this.props.children;
    }

    if (this.props.fallback) {
      return this.props.fallback(this.state.message);
    }

    return (
      <div className="panel-error" role="alert">
        <strong className="panel-error-title">{this.props.label}</strong>
        <span className="panel-error-detail">{this.state.message}</span>
      </div>
    );
  }
}
