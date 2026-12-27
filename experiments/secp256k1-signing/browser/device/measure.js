// Measures what the user's own device has to compute. Nothing is sent anywhere.

function call(worker, job, ...args) {
  return new Promise((resolve, reject) => {
    worker.onerror = (event) => reject(new Error(event.message || 'worker failed'));
    worker.onmessage = ({ data }) => ('error' in data ? reject(new Error(data.error)) : resolve(data));
    worker.postMessage({ job, args });
  });
}

const newWorker = () => new Worker('./worker.js', { type: 'module' });

/** All workers search at the same time. The first four primes found are used. */
async function findPrimes(count) {
  const workers = Array.from({ length: count }, newWorker);
  const primes = [];
  const start = performance.now();
  try {
    await new Promise((resolve, reject) => {
      for (const worker of workers) {
        const search = async () => {
          while (primes.length < 4) {
            const found = await call(worker, 'prime');
            if (primes.length < 4) primes.push(found);
          }
          resolve();
        };
        search().catch(reject);
      }
    });
  } finally {
    workers.forEach((worker) => worker.terminate());
  }
  return {
    wall_ms: performance.now() - start,
    each_ms: primes.map((prime) => prime.elapsed_ms),
    json: `[${primes.map((prime) => prime.output).join(',')}]`
  };
}

/** Middle value, the value that 9 of 10 runs stay at or below (nearest rank), and the slowest run. */
export function summarize(values) {
  const sorted = [...values].sort((a, b) => a - b);
  const rank = (share) => sorted[Math.ceil(sorted.length * share) - 1];
  return sorted.length ? { runs: sorted.length, median: rank(0.5), p90: rank(0.9), slowest: sorted.at(-1) } : { runs: 0 };
}

const doneAt = (party, delay) => party.done_after_ms_by_one_way_delay.find((entry) => entry.delay_ms === delay).done_ms;

function summary(setups, signatures) {
  const finished = setups.filter((setup) => setup.protocol);
  return {
    primes_ms: summarize(setups.map((setup) => setup.primes_ms)),
    setup_own_work_ms: summarize(finished.map((setup) => setup.protocol.device.own_ms)),
    key_ready_50ms_delay_ms: summarize(finished.map((setup) => setup.primes_ms + doneAt(setup.protocol.device, 50))),
    sign_own_work_ms: summarize(signatures.map((signature) => signature.device.own_ms)),
    sign_50ms_delay_ms: summarize(signatures.map((signature) => doneAt(signature.device, 50)))
  };
}

/** Returns what was measured. If a run fails, `error` says where and why, and all values so far are kept. */
export async function measure({ setups, signatures, workers, onProgress = () => {} }) {
  const partners = await (await fetch('./partner-primes.test-only.json')).json();
  const result = {
    started: new Date().toISOString(),
    user_agent: navigator.userAgent,
    logical_cpus: navigator.hardwareConcurrency,
    memory_gb: navigator.deviceMemory ?? null,
    prime_workers: workers,
    hidden_ms: 0,
    setups: [],
    signatures: []
  };
  let hiddenSince = document.hidden ? performance.now() : null;
  const settle = () => {
    if (hiddenSince !== null) result.hidden_ms += performance.now() - hiddenSince;
    hiddenSince = document.hidden ? performance.now() : null;
  };
  document.addEventListener('visibilitychange', settle);
  const worker = newWorker();
  let current = '';
  const update = (step) => {
    current = step;
    settle();
    result.summary = summary(result.setups, result.signatures);
    onProgress(step, result);
  };
  try {
    for (let run = 1; run <= setups; run += 1) {
      update(`Setup ${run} of ${setups}: searching for prime numbers`);
      const primes = await findPrimes(workers);
      const setup = { primes_ms: primes.wall_ms, each_prime_ms: primes.each_ms };
      result.setups.push(setup);
      update(`Setup ${run} of ${setups}: creating the key`);
      const created = await call(worker, 'setup', primes.json, ...partners.map((set) => JSON.stringify(set)));
      setup.protocol = JSON.parse(created.output);
    }
    for (let run = 1; run <= signatures; run += 1) {
      update(`Signature ${run} of ${signatures}`);
      result.signatures.push(JSON.parse((await call(worker, 'sign')).output));
    }
    update('Finished');
  } catch (error) {
    result.error = `${current}: ${error.message}`;
    update(`Stopped at "${current}". ${error.message}`);
  } finally {
    worker.terminate();
    document.removeEventListener('visibilitychange', settle);
  }
  return result;
}
