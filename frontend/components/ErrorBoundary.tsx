"use client";
import React from "react";
import { AlertTriangle } from "lucide-react";
import { useT } from "@/lib/useT";

function Fallback({ onReset }: { onReset: () => void }) {
  const t = useT();
  return (
    <div className="flex flex-col items-center justify-center min-h-[60vh] gap-4 text-center px-4">
      <div className="w-12 h-12 rounded-full bg-destructive/10 flex items-center justify-center">
        <AlertTriangle className="w-6 h-6 text-destructive" />
      </div>
      <div>
        <h2 className="text-lg font-semibold">{t("error.boundaryTitle")}</h2>
        <p className="text-sm text-muted-foreground mt-1 max-w-md">{t("error.boundaryDesc")}</p>
      </div>
      <div className="flex gap-2">
        <button
          onClick={onReset}
          className="px-4 py-2 rounded-lg bg-primary text-primary-foreground text-sm font-medium hover:opacity-90 transition-opacity"
        >
          {t("error.boundaryRetry")}
        </button>
        <button
          onClick={() => { window.location.href = "/dashboard"; }}
          className="px-4 py-2 rounded-lg border border-border text-sm hover:bg-muted transition-colors"
        >
          {t("error.boundaryHome")}
        </button>
      </div>
    </div>
  );
}

interface Props {
  children: React.ReactNode;
  /** Changing this value (e.g. the route pathname) clears a captured error so
   *  navigating away from a broken screen recovers automatically. */
  resetKey?: unknown;
}
interface State {
  hasError: boolean;
}

/**
 * Catches render-time errors in its subtree and shows a friendly fallback
 * instead of unmounting the whole React tree (which currently leaves the user
 * staring at a blank page). Class component because error boundaries require
 * the lifecycle methods React only exposes to classes.
 */
export default class ErrorBoundary extends React.Component<Props, State> {
  state: State = { hasError: false };

  static getDerivedStateFromError(): State {
    return { hasError: true };
  }

  componentDidUpdate(prev: Props) {
    if (this.state.hasError && prev.resetKey !== this.props.resetKey) {
      this.setState({ hasError: false });
    }
  }

  componentDidCatch(error: unknown, info: unknown) {
    // Log so it reaches the console / Sentry (if wired) without crashing the app.
    console.error("ErrorBoundary caught:", error, info);
  }

  render() {
    if (this.state.hasError) {
      return <Fallback onReset={() => this.setState({ hasError: false })} />;
    }
    return this.props.children;
  }
}
