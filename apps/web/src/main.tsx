import { Profiler, StrictMode, type ProfilerOnRenderCallback } from 'react';
import { createRoot } from 'react-dom/client';
import { ReadOnlyJourney } from './features/read-only-journey/ReadOnlyJourney';
import './styles/tokens.css';
import './styles/base.css';

const recordRender: ProfilerOnRenderCallback = (
  id,
  phase,
  actualDuration,
  baseDuration,
  startTime,
  commitTime
) => {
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
    {import.meta.env.MODE === 'profiling' ? (
      <Profiler id="Read-only journey render" onRender={recordRender}>
        {app}
      </Profiler>
    ) : (
      app
    )}
  </StrictMode>
);
