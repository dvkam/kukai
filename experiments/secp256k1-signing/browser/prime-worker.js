import init, { generate_prime_set_json } from '/quorum.js';

self.onmessage = async (event) => {
  if (event.data !== 'generate') {
    return;
  }
  try {
    await init();
    const start = performance.now();
    const json = generate_prime_set_json();
    postMessage({ json, elapsed_ms: performance.now() - start });
  } catch (error) {
    postMessage({ error: String(error) });
  }
};
