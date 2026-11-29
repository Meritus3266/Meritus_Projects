import type { ReactNode } from 'react';

export function Splash({ children }: { children?: ReactNode }) {
  return (
    <div className="splash">
      {children ?? (
        <>
          <span className="spinner" aria-hidden="true" />
          <p className="splash-text">Loading</p>
        </>
      )}
    </div>
  );
}
