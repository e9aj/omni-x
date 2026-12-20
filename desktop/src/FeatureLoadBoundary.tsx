import { Component, type ReactNode } from "react";

export class FeatureLoadBoundary extends Component<{ children: ReactNode; feature?: string }, { failed: boolean }> {
  state = { failed: false };
  static getDerivedStateFromError() { return { failed: true }; }
  render() {
    if (this.state.failed) return <section role="alert"><p>{this.props.feature || "Studio"} could not load. Your workspace draft remains in memory until you close or reload the workspace.</p><button type="button" onClick={() => { if (window.confirm("Reload the workspace? Unsaved drafts will be lost.")) window.location.reload(); }}>Reload workspace</button></section>;
    return this.props.children;
  }
}
