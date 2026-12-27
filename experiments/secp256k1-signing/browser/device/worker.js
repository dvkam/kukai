import init, { device_prime, device_setup, device_sign } from './quorum.js';

const ready = init();
const jobs = { prime: device_prime, setup: device_setup, sign: device_sign };

self.onmessage = async ({ data: { job, args } }) => {
  try {
    await ready;
    const start = performance.now();
    const output = jobs[job](...args);
    postMessage({ output, elapsed_ms: performance.now() - start });
  } catch (error) {
    postMessage({ error: String(error) });
  }
};
