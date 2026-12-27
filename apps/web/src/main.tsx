import { Profiler, StrictMode, type ProfilerOnRenderCallback } from 'react';
import { createRoot } from 'react-dom/client';
import { ReadOnlyJourney } from './features/read-only-journey/ReadOnlyJourney';
import './styles/tokens.css';
import './styles/base.css';

type PerfRenderEntry = Readonly<{
  id: string;
  phase: 'mount' | 'update' | 'nested-update';
  actualDuration: number;
  baseDuration: number;
  startTime: number;
  commitTime: number;
}>;

declare global {
  interface Window {
    __PERF__?: PerfRenderEntry[];
  }
}

const isProfileMode = import.meta.env.MODE === 'profile';

if (isProfileMode) {
  window.__PERF__ ??= [];
}

const recordRender: ProfilerOnRenderCallback = (
  id,
  phase,
  actualDuration,
  baseDuration,
  startTime,
  commitTime
) => {
  window.__PERF__?.push({
    id,
    phase,
    actualDuration,
    baseDuration,
    startTime,
    commitTime
  });
  performance.measure(id, {
    start: startTime,
    end: commitTime,
    detail: { phase, actualDuration, baseDuration }
  });
};

const root = document.getElementById('root');
if (!root) {
  throw new Error('Web application mount point is missing');
}

const app = <ReadOnlyJourney />;
createRoot(root).render(
  <StrictMode>
    {isProfileMode ? (
      <Profiler id="Read-only journey render" onRender={recordRender}>
        {app}
      </Profiler>
    ) : (
      app
    )}
  </StrictMode>
);
