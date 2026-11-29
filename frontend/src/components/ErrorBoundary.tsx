import { Component, type ReactNode } from 'react';

// A screen that crashes should not leave a blank page.
export class ErrorBoundary extends Component<{ children: ReactNode }, { failed: boolean }> {
  state = { failed: false };
  static getDerivedStateFromError() {
    return { failed: true };
  }
  render() {
    if (!this.state.failed) return this.props.children;
    return (
      <div className="splash">
        <p className="splash-text">Something went wrong.</p>
        <button className="btn btn-primary" onClick={() => window.location.assign('/')}>
          Reload
        </button>
      </div>
    );
  }
}
