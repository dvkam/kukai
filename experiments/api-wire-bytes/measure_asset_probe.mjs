#!/usr/bin/env node
import { spawn } from 'node:child_process';
import fs from 'node:fs';
import http from 'node:http';
import net from 'node:net';
import path from 'node:path';

const DEFAULT_CID = 'bafkreicwxhrrl3ufhrzia3ecktgwwxgoyybk3vksmeazq7kosafpu47vbq';
const HOST = 'data.mantodev.com';

function argValue(name, fallback) {
  const index = process.argv.indexOf(name);
  return index >= 0 && process.argv[index + 1] ? process.argv[index + 1] : fallback;
}

const outputPath = argValue('--output', null);
const settleMs = Number(argValue('--settle-ms', '1500'));
const throttleLatencyMs = Number(argValue('--latency-ms', '0'));
const throttleDownloadBytes = Number(argValue('--download-bytes-per-second', '-1'));
const cid = argValue('--cid', DEFAULT_CID);
const metadataMimeType = argValue('--metadata-mime', 'image/jpeg');
const flowMode = argValue('--mode', 'render');
const overrideUrl = argValue('--url', null);
const autoplay = process.argv.includes('--autoplay');
const keepNetlog = process.argv.includes('--keep-netlog');
const chromeBin = process.env.CHROME_BIN || 'google-chrome';
const sizes = argValue('--sizes', 'small,medium,gallery,raw')
  .split(',')
  .map((size) => size.trim())
  .filter(Boolean);

function sleep(ms) {
  return new Promise((resolve) => setTimeout(resolve, ms));
}

function getJson(port, urlPath) {
  return new Promise((resolve, reject) => {
    http
      .get({ host: '127.0.0.1', port, path: urlPath }, (response) => {
        let data = '';
        response.on('data', (chunk) => (data += chunk));
        response.on('end', () => {
          try {
            resolve(JSON.parse(data));
          } catch (error) {
            reject(error);
          }
        });
      })
      .on('error', reject);
  });
}

function freePort() {
  return new Promise((resolve, reject) => {
    const server = net.createServer();
    server.on('error', reject);
    server.listen(0, '127.0.0.1', () => {
      const { port } = server.address();
      server.close(() => resolve(port));
    });
  });
}

class Cdp {
  constructor(webSocketUrl) {
    this.id = 0;
    this.pending = new Map();
    this.events = [];
    this.ws = new WebSocket(webSocketUrl);
    this.ws.onmessage = (event) => {
      const message = JSON.parse(event.data);
      if (message.id && this.pending.has(message.id)) {
        const { resolve, reject } = this.pending.get(message.id);
        this.pending.delete(message.id);
        message.error ? reject(new Error(JSON.stringify(message.error))) : resolve(message.result);
      } else if (message.method) {
        this.events.push(message);
      }
    };
  }

  open() {
    return new Promise((resolve, reject) => {
      this.ws.onopen = resolve;
      this.ws.onerror = reject;
    });
  }

  send(method, params = {}) {
    return new Promise((resolve, reject) => {
      const id = ++this.id;
      this.pending.set(id, { resolve, reject });
      this.ws.send(JSON.stringify({ id, method, params }));
    });
  }

  close() {
    this.ws.close();
  }
}

async function connectPage(port) {
  for (let i = 0; i < 80; i++) {
    try {
      await getJson(port, '/json/version');
      const target = (await getJson(port, '/json/list')).find((entry) => entry.type === 'page');
      if (target) {
        const cdp = new Cdp(target.webSocketDebuggerUrl);
        await cdp.open();
        return cdp;
      }
    } catch {}
    await sleep(100);
  }
  throw new Error(`Timed out waiting for Chrome CDP on port ${port}`);
}

function parseNetlog(filePath, allowNoMedia = false) {
  const netlog = JSON.parse(fs.readFileSync(filePath, 'utf8'));
  const eventNames = new Map(Object.entries(netlog.constants.logEventTypes).map(([name, id]) => [id, name]));
  const endpoints = new Set();
  const transportSources = new Map();

  for (const event of netlog.events) {
    const name = eventNames.get(event.type);
    const params = event.params || {};
    if (name === 'HOST_RESOLVER_DNS_TASK_EXTRACTION_RESULTS') {
      for (const result of params.results || []) {
        if (result.domain_name === HOST) {
          for (const endpoint of result.endpoints || []) {
            endpoints.add(endpoint.address);
          }
        }
      }
    }
  }

  for (const event of netlog.events) {
    const name = eventNames.get(event.type);
    const params = event.params || {};
    if ((name === 'UDP_CONNECT' || name === 'SOCKET_CONNECT') && endpoints.has(String(params.address || '').split(':')[0])) {
      transportSources.set(event.source.id, params.address);
    }
  }

  let receivedBytes = 0;
  let sentBytes = 0;
  for (const event of netlog.events) {
    if (!transportSources.has(event.source.id)) {
      continue;
    }
    const name = eventNames.get(event.type);
    if (name === 'UDP_BYTES_RECEIVED' || name === 'SOCKET_BYTES_RECEIVED') {
      receivedBytes += event.params?.byte_count || 0;
    } else if (name === 'UDP_BYTES_SENT' || name === 'SOCKET_BYTES_SENT') {
      sentBytes += event.params?.byte_count || 0;
    }
  }

  const mediaStreams = new Map();
  const streamBytes = new Map();
  for (const event of netlog.events) {
    const name = eventNames.get(event.type);
    const params = event.params || {};
    if (name === 'HTTP3_HEADERS_SENT') {
      const headers = params.headers || [];
      const authority = headers.find((header) => header.startsWith(':authority: '))?.slice(':authority: '.length);
      const pathHeader = headers.find((header) => header.startsWith(':path: '))?.slice(':path: '.length);
      if (authority === HOST && (pathHeader?.startsWith('/media/') || pathHeader?.startsWith('/ipfs/'))) {
        mediaStreams.set(`${event.source.id}:${params.stream_id}`, pathHeader);
      }
    } else if (name === 'QUIC_SESSION_STREAM_FRAME_RECEIVED') {
      const key = `${event.source.id}:${params.stream_id}`;
      streamBytes.set(key, (streamBytes.get(key) || 0) + (params.length || 0));
    }
  }
  let mediaStreamBytes = 0;
  const mediaStreamDetails = [];
  for (const [key, pathHeader] of mediaStreams) {
    const bytes = streamBytes.get(key) || 0;
    mediaStreamBytes += bytes;
    mediaStreamDetails.push({ stream: key, path: pathHeader, bytes });
  }

  if (!mediaStreams.size && allowNoMedia) {
    return {
      mediaStreamBytes: 0,
      mediaRequestCount: 0,
      mediaStreamDetails: [],
      receivedBytes: 0,
      sentBytes: 0,
      endpoints: [],
      transports: []
    };
  }
  if (!endpoints.size) {
    throw new Error(`No DNS result for ${HOST} found in ${filePath}`);
  }
  if (!transportSources.size) {
    throw new Error(`No transport connection to ${HOST} found in ${filePath}`);
  }
  if (!mediaStreams.size) {
    throw new Error(`No HTTP/3 media request stream found in ${filePath}`);
  }
  return {
    mediaStreamBytes,
    mediaRequestCount: mediaStreams.size,
    mediaStreamDetails,
    receivedBytes,
    sentBytes,
    endpoints: [...endpoints].sort(),
    transports: [...transportSources.values()].sort()
  };
}

async function stopChrome(chrome, cdp) {
  const exited = new Promise((resolve) => chrome.once('exit', resolve));
  try {
    await cdp.send('Browser.close');
  } catch {
    try {
      chrome.kill('SIGTERM');
    } catch {}
  }
  await Promise.race([
    exited,
    sleep(5000).then(() => {
      try {
        chrome.kill('SIGKILL');
      } catch {}
    })
  ]);
}

async function startPageServer() {
  const server = http.createServer((request, response) => {
    response.writeHead(200, { 'content-type': 'text/html' });
    response.end('<html>asset probe measurement</html>');
  });
  await new Promise((resolve, reject) => {
    server.once('error', reject);
    server.listen(0, '127.0.0.1', resolve);
  });
  return { server, url: `http://127.0.0.1:${server.address().port}/` };
}

async function runScenario(size, strategy, runId) {
  const port = await freePort();
  const profile = `/tmp/kukai-asset-probe-profile-${process.pid}-${runId}`;
  const netlogPath = `/tmp/kukai-asset-probe-netlog-${process.pid}-${runId}.json`;
  fs.rmSync(profile, { recursive: true, force: true });
  fs.rmSync(netlogPath, { force: true });

  const chrome = spawn(
    chromeBin,
    [
      '--headless=new',
      '--disable-gpu',
      '--no-sandbox',
      '--disable-background-networking',
      '--disable-component-update',
      '--disable-sync',
      '--disable-default-apps',
      '--no-first-run',
      '--no-default-browser-check',
      `--remote-debugging-port=${port}`,
      `--user-data-dir=${profile}`,
      `--log-net-log=${netlogPath}`,
      '--net-log-capture-mode=Default',
      'about:blank'
    ],
    { stdio: ['ignore', 'ignore', 'ignore'] }
  );

  let cdp;
  const pageServer = await startPageServer();
  try {
    cdp = await connectPage(port);
    await cdp.send('Page.enable');
    await cdp.send('Network.enable');
    if (throttleLatencyMs || throttleDownloadBytes >= 0) {
      await cdp.send('Network.emulateNetworkConditions', {
        offline: false,
        latency: throttleLatencyMs,
        downloadThroughput: throttleDownloadBytes,
        uploadThroughput: throttleDownloadBytes
      });
    }
    await cdp.send('Page.navigate', { url: pageServer.url });
    await sleep(300);

    const mediaPath = size === 'raw' ? 'ipfs' : `media/${size}/ipfs`;
    const url = overrideUrl ? `${overrideUrl}${overrideUrl.includes('?') ? '&' : '?'}probe=${runId}` : `https://${HOST}/${mediaPath}/${cid}?probe=${runId}`;
    const expression = `(async()=>{
      const url=${JSON.stringify(url)};
      const strategy=${JSON.stringify(strategy)};
      const flowMode=${JSON.stringify(flowMode)};
      const renderMedia=(mimeType)=>new Promise((resolve,reject)=>{
        const timeout=setTimeout(()=>reject(new Error('media render timed out')),10000);
        const done=()=>{clearTimeout(timeout);resolve()};
        const fail=()=>{clearTimeout(timeout);reject(new Error('media render failed'))};
        if (mimeType?.startsWith('video/') || mimeType?.startsWith('audio/')) {
          const media=document.createElement(mimeType.startsWith('video/') ? 'video' : 'audio');
          media.preload=${autoplay} ? 'auto' : 'metadata';
          media.autoplay=${autoplay};
          media.muted=${autoplay};
          media.crossOrigin='anonymous';
          media.onloadeddata=done;
          media.onerror=fail;
          media.src=url;
          document.body.appendChild(media);
        } else {
          const image=new Image();
          image.crossOrigin='anonymous';
          image.onload=done;
          image.onerror=fail;
          image.src=url;
        }
      });
      let mimeType;
      if (strategy === 'legacy') {
        const response=await fetch(url,{method:'GET'});
        mimeType=response.headers.get('content-type');
      } else if (strategy === 'aborted') {
        const response=await fetch(url,{method:'GET'});
        mimeType=response.headers.get('content-type');
        response.body?.cancel().catch(()=>{});
      } else if (strategy === 'ranged') {
        const response=await fetch(url,{method:'GET',headers:{Range:'bytes=0-0'}});
        mimeType=response.headers.get('content-type');
        response.body?.cancel().catch(()=>{});
      } else if (strategy === 'head') {
        const response=await fetch(url,{method:'HEAD'});
        mimeType=response.headers.get('content-type');
      } else {
        mimeType=${JSON.stringify(metadataMimeType)};
      }
      if (flowMode === 'render') {
        await renderMedia(mimeType);
      }
      await new Promise((resolve)=>setTimeout(resolve,${settleMs}));
      return {mimeType};
    })()`;
    const evaluated = await cdp.send('Runtime.evaluate', { expression, awaitPromise: true, returnByValue: true });
    if (evaluated.exceptionDetails) {
      throw new Error(`${strategy}/${size} browser scenario failed: ${JSON.stringify(evaluated.exceptionDetails)}`);
    }
    await stopChrome(chrome, cdp);
    cdp.close();

    const traffic = parseNetlog(netlogPath, strategy === 'optimized' && flowMode === 'probe-only');
    return {
      ...traffic,
      mimeType: evaluated.result.value.mimeType
    };
  } finally {
    if (cdp) {
      cdp.close();
    }
    if (chrome.exitCode === null && !chrome.killed) {
      try {
        chrome.kill('SIGKILL');
      } catch {}
    }
    await new Promise((resolve) => pageServer.server.close(resolve));
    fs.rmSync(profile, { recursive: true, force: true });
    if (!keepNetlog) {
      fs.rmSync(netlogPath, { force: true });
    } else {
      console.log(`kept netlog ${netlogPath}`);
    }
  }
}

async function main() {
  const rows = [];
  let runCounter = 0;
  for (const size of sizes) {
    const legacy = await runScenario(size, 'legacy', `${process.pid}-${++runCounter}`);
    const aborted = await runScenario(size, 'aborted', `${process.pid}-${++runCounter}`);
    const ranged = await runScenario(size, 'ranged', `${process.pid}-${++runCounter}`);
    const head = await runScenario(size, 'head', `${process.pid}-${++runCounter}`);
    const optimized = await runScenario(size, 'optimized', `${process.pid}-${++runCounter}`);
    const category = (mimeType) => mimeType?.split('/')[0];
    if (category(legacy.mimeType) !== category(optimized.mimeType) || category(legacy.mimeType) !== category(aborted.mimeType) || category(legacy.mimeType) !== category(ranged.mimeType) || category(legacy.mimeType) !== category(head.mimeType)) {
      throw new Error(`MIME category mismatch for ${size}: ${legacy.mimeType} vs ${aborted.mimeType} vs ${ranged.mimeType} vs ${head.mimeType} vs ${optimized.mimeType}`);
    }
    const compare = (candidate) => ({
      mediaStreamReductionBytes: legacy.mediaStreamBytes - candidate.mediaStreamBytes,
      mediaStreamReductionPct: legacy.mediaStreamBytes ? (100 * (legacy.mediaStreamBytes - candidate.mediaStreamBytes)) / legacy.mediaStreamBytes : null,
      receivedReductionBytes: legacy.receivedBytes - candidate.receivedBytes,
      receivedReductionPct: legacy.receivedBytes ? (100 * (legacy.receivedBytes - candidate.receivedBytes)) / legacy.receivedBytes : null,
      sentDeltaBytes: candidate.sentBytes - legacy.sentBytes
    });
    rows.push({
      size,
      mimeType: legacy.mimeType,
      legacy,
      aborted,
      ranged,
      head,
      optimized,
      abortedComparison: compare(aborted),
      rangedComparison: compare(ranged),
      headComparison: compare(head),
      optimizedComparison: compare(optimized)
    });
  }

  const summarize = (key) => rows.reduce(
    (acc, row) => {
      acc.mediaStreamBytes += row[key].mediaStreamBytes;
      acc.receivedBytes += row[key].receivedBytes;
      acc.sentBytes += row[key].sentBytes;
      return acc;
    },
    { mediaStreamBytes: 0, receivedBytes: 0, sentBytes: 0 }
  );
  const totals = { legacy: summarize('legacy'), aborted: summarize('aborted'), ranged: summarize('ranged'), head: summarize('head'), optimized: summarize('optimized') };
  for (const key of ['aborted', 'ranged', 'head', 'optimized']) {
    totals[`${key}Comparison`] = {
      mediaStreamReductionBytes: totals.legacy.mediaStreamBytes - totals[key].mediaStreamBytes,
      mediaStreamReductionPct: (100 * (totals.legacy.mediaStreamBytes - totals[key].mediaStreamBytes)) / totals.legacy.mediaStreamBytes,
      receivedReductionBytes: totals.legacy.receivedBytes - totals[key].receivedBytes,
      receivedReductionPct: (100 * (totals.legacy.receivedBytes - totals[key].receivedBytes)) / totals.legacy.receivedBytes,
      sentDeltaBytes: totals[key].sentBytes - totals.legacy.sentBytes
    };
  }

  const result = {
    measuredAt: new Date().toISOString(),
    methodology:
      'One fresh headless Chromium profile and one real local HTTP origin per scenario. Each scenario performs the collectible MIME flow and, in render mode, immediately renders the same media URL; probe-only mode models the hidden audio detector for non-audio media. Chromium netlog byte counts are summed only for UDP/TCP sockets connected to the data.mantodev DNS endpoints. Counts are encrypted transport payload bytes received/sent by the client, including TLS/QUIC handshake and protocol overhead but excluding IP/link framing, DNS and unrelated hosts. legacy lets the header-only GET continue downloading; aborted cancels the response body after headers; ranged requests bytes=0-0 and also cancels any ignored body after headers; head uses a bodyless HEAD probe; optimized performs no probe; render-mode optimized/aborted rows are counterfactual controls rather than the normal-rendering implementation. mediaStreamBytes is the exact plaintext HTTP/3 stream bytes received for the probe plus rendering requests, including response headers and HTTP/3 frame overhead. The raw case uses the same /ipfs/ URL shape as the app. Because compared scenarios have the same responses, differences in this total are response-body byte differences. Image scenarios render an img; audio/video scenarios render a preload=metadata media element, matching the app unless --autoplay is set for the hidden audio-positive control.',
    cid,
    metadataMimeType,
    flowMode,
    autoplay,
    overrideUrl,
    rows,
    totals
  };
  const json = `${JSON.stringify(result, null, 2)}\n`;
  if (outputPath) {
    fs.mkdirSync(path.dirname(outputPath), { recursive: true });
    fs.writeFileSync(outputPath, json);
  }
  console.log(json);
}

main().catch((error) => {
  console.error(error);
  process.exit(1);
});
