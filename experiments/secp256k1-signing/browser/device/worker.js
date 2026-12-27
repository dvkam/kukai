import init, { device_prime, device_report_panics, device_setup, device_sign } from './quorum.js';

let panic;
self.reportPanic = (reason) => {
  panic = reason;
};

const ready = init().then(device_report_panics);
const jobs = { prime: device_prime, setup: device_setup, sign: device_sign };

self.onmessage = async ({ data: { job, args } }) => {
  try {
    await ready;
    const start = performance.now();
    const output = jobs[job](...args);
    postMessage({ output, elapsed_ms: performance.now() - start });
  } catch (error) {
    postMessage({ error: panic ?? String(error) });
  }
};
