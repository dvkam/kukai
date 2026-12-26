/* exported runCustodyPhase1, runCustodyPhase2 */
// Runs inside an isolated localhost test origin in headless Chromium.
// Exercises WebCrypto (non-extractable AES-GCM), IndexedDB, WebAuthn PRF,
// and the frost-ed25519 3.0.0 WebAssembly core using temporary synthetic keys.

const DB_NAME = 'kukai-custody-p305';
const DB_VERSION = 1;
const STORE_DEVICE = 'device_shares';
const STORE_PRF = 'prf_wrapped_shares';

/**
 * @typedef {{
 *   device: string,
 *   service: string,
 *   recovery: string,
 *   public_key_package: string,
 *   verifying_key: string
 * }} GroupJson
 */

/**
 * @typedef {{
 *   seq: number,
 *   case_id: string,
 *   event: string,
 *   generation: number,
 *   session_id: string | null,
 *   verdict: string
 * }} TraceEvent
 */

/**
 * @typedef {{
 *   deviceId: string,
 *   accountId: string,
 *   generation: number,
 *   verifyingKeyHex: string,
 *   wrappingKey: CryptoKey,
 *   iv: Uint8Array,
 *   ciphertext: ArrayBuffer,
 *   aad: string
 * }} DeviceShareRecord
 */

/**
 * @typedef {{
 *   deviceId: string,
 *   credentialId: ArrayBuffer,
 *   salt: Uint8Array,
 *   iv: Uint8Array,
 *   ciphertext: ArrayBuffer,
 *   aad: string
 * }} PrfShareRecord
 */

/**
 * @typedef {{
 *   serviceHex: string,
 *   recoveryHex: string,
 *   publicPkgHex: string,
 *   verifyingKeyHex: string,
 *   deviceShareFingerprint: string,
 *   prfCredentialIdHex: string,
 *   prfSaltHex: string
 * }} PeerFixture
 */

/** @returns {CustodyWasmModule} */
function wasmCore() {
  const mod = window.__custodyWasm;
  if (!mod) throw new Error('WASM custody module not initialized');
  return mod;
}

/** @param {Uint8Array} bytes @returns {string} */
function bytesToHex(bytes) {
  let out = '';
  for (let i = 0; i < bytes.length; i += 1) {
    out += bytes[i].toString(16).padStart(2, '0');
  }
  return out;
}

/** @param {string} hex @returns {Uint8Array} */
function hexToBytes(hex) {
  const buffer = new ArrayBuffer(hex.length / 2);
  const out = new Uint8Array(buffer);
  for (let i = 0; i < out.length; i += 1) {
    out[i] = parseInt(hex.slice(i * 2, i * 2 + 2), 16);
  }
  return out;
}

/** @param {string} text @returns {Uint8Array} */
function utf8Bytes(text) {
  const encoded = new TextEncoder().encode(text);
  const buffer = new ArrayBuffer(encoded.byteLength);
  const copy = new Uint8Array(buffer);
  copy.set(encoded);
  return copy;
}

/** @param {number} length @returns {Uint8Array} */
function randomBytes(length) {
  const buffer = new ArrayBuffer(length);
  const view = new Uint8Array(buffer);
  crypto.getRandomValues(view);
  return view;
}

/** @param {CryptoKey} key @returns {Promise<string>} */
async function assertNonExtractable(key) {
  if (key.extractable !== false) {
    throw new Error('Expected CryptoKey.extractable to be false');
  }
  try {
    await crypto.subtle.exportKey('raw', key);
  } catch (error) {
    if (error instanceof DOMException && error.name === 'InvalidAccessError') {
      return 'InvalidAccessError';
    }
    throw error;
  }
  throw new Error('exportKey unexpectedly succeeded on non-extractable key');
}

/** @returns {Promise<IDBDatabase>} */
function openCustodyDb() {
  return new Promise((resolve, reject) => {
    const request = indexedDB.open(DB_NAME, DB_VERSION);
    request.onupgradeneeded = () => {
      const db = request.result;
      if (!db.objectStoreNames.contains(STORE_DEVICE)) {
        db.createObjectStore(STORE_DEVICE, { keyPath: 'deviceId' });
      }
      if (!db.objectStoreNames.contains(STORE_PRF)) {
        db.createObjectStore(STORE_PRF, { keyPath: 'deviceId' });
      }
    };
    request.onsuccess = () => resolve(request.result);
    request.onerror = () => reject(request.error || new Error('IndexedDB open failed'));
  });
}

/**
 * @template T
 * @param {IDBDatabase} db
 * @param {string} storeName
 * @param {'readonly' | 'readwrite'} mode
 * @param {(store: IDBObjectStore) => IDBRequest<T>} fn
 * @returns {Promise<T>}
 */
function idbOp(db, storeName, mode, fn) {
  return new Promise((resolve, reject) => {
    const tx = db.transaction(storeName, mode);
    const store = tx.objectStore(storeName);
    const req = fn(store);
    req.onsuccess = () => resolve(req.result);
    req.onerror = () => reject(req.error || new Error('IndexedDB operation failed'));
  });
}

/** @param {string} aad @param {Uint8Array} plaintext @param {CryptoKey} key */
async function wrapShare(aad, plaintext, key) {
  const iv = randomBytes(12);
  const ciphertext = await crypto.subtle.encrypt({ name: 'AES-GCM', iv, additionalData: utf8Bytes(aad) }, key, plaintext);
  return { iv, ciphertext };
}

/** @param {string} aad @param {Uint8Array} iv @param {ArrayBuffer} ciphertext @param {CryptoKey} key */
async function unwrapShare(aad, iv, ciphertext, key) {
  const plain = await crypto.subtle.decrypt({ name: 'AES-GCM', iv, additionalData: utf8Bytes(aad) }, key, ciphertext);
  return new Uint8Array(plain);
}

/** @returns {Promise<PublicKeyCredential>} */
async function registerPrfPasskey() {
  const credential = await navigator.credentials.create({
    publicKey: {
      challenge: randomBytes(32),
      rp: { name: 'Kukai Custody PoC' },
      user: { id: randomBytes(16), name: 'custody-fixture', displayName: 'Custody Fixture' },
      pubKeyCredParams: [{ type: 'public-key', alg: -7 }],
      authenticatorSelection: { userVerification: 'required' },
      extensions: { prf: {} },
      timeout: 8000
    }
  });
  if (!(credential instanceof window.PublicKeyCredential)) {
    throw new Error('Passkey registration failed');
  }
  if (credential.getClientExtensionResults().prf?.enabled !== true) {
    throw new Error('Virtual authenticator did not enable PRF');
  }
  return credential;
}

/** @param {ArrayBuffer} credentialId @param {Uint8Array} salt @returns {Promise<CryptoKey>} */
async function derivePrfWrappingKey(credentialId, salt) {
  const assertion = await navigator.credentials.get({
    publicKey: {
      challenge: randomBytes(32),
      allowCredentials: [{ type: 'public-key', id: credentialId }],
      userVerification: 'required',
      extensions: { prf: { eval: { first: salt } } },
      timeout: 8000
    }
  });
  if (!(assertion instanceof window.PublicKeyCredential)) {
    throw new Error('Passkey assertion failed');
  }
  const output = assertion.getClientExtensionResults().prf?.results?.first;
  if (!output || output.byteLength !== 32) {
    throw new Error('PRF output missing');
  }
  const key = await crypto.subtle.importKey('raw', output, 'AES-GCM', false, ['encrypt', 'decrypt']);
  await assertNonExtractable(key);
  return key;
}

/**
 * Local device session handle: enforces lock state before returning an unlocked share.
 * @param {string} initialShareHex
 */
function createDeviceHandle(initialShareHex) {
  /** @type {string | null} */
  let unlocked = initialShareHex;
  return {
    lock() {
      unlocked = null;
    },
    /** @param {string} shareHex */
    unlock(shareHex) {
      unlocked = shareHex;
    },
    /** @param {string} sessionId @param {string} signingPackageHex @param {string} noncesHex */
    signRound2(sessionId, signingPackageHex, noncesHex) {
      if (unlocked === null) {
        return { ok: false, error: 'LOCKED', sessionId, sigShareHex: null };
      }
      const sigShareHex = wasmCore().round2_sign_single_hex(unlocked, noncesHex, signingPackageHex);
      return { ok: true, error: null, sessionId, sigShareHex };
    }
  };
}

/**
 * Honest service signing gate. Approvals are recorded per payload digest, separately from the
 * signing request. The gate digests the bytes it is asked to sign, creates its own nonces and
 * signing package, uses up the approval when it opens a session, and releases its Round-2 share at
 * most once per session. Only the enrolled device of the active generation can open a session.
 * @param {number} initialGen
 * @param {string} initialServiceShareHex
 * @param {string} initialDeviceId
 * @param {(noncesHex: string) => void} trackNonces reports nonces so the leak audit can search for them
 */
function createServiceGate(initialGen, initialServiceShareHex, initialDeviceId, trackNonces) {
  let activeGeneration = initialGen;
  let serviceShareHex = initialServiceShareHex;
  /** @type {string | null} */
  let enrolledDevice = initialDeviceId;
  /** @type {Map<string, { iosConfirmed: boolean }>} */
  const approvals = new Map();
  /** Payloads that need iOS confirmation. Never cleared, so no later approval drops it. @type {Set<string>} */
  const iosRequired = new Set();
  /** @type {Map<string, { deviceId: string | null, generation: number, signingPackage: string, nonces: string | null }>} */
  const sessions = new Map();

  return {
    /** @param {string} digest @param {boolean} requiresIos */
    approve(digest, requiresIos) {
      if (requiresIos) iosRequired.add(digest);
      approvals.set(digest, { iosConfirmed: false });
    },
    /** @param {string} digest */
    confirmOnIos(digest) {
      const approval = approvals.get(digest);
      if (approval) approval.iosConfirmed = true;
    },
    /** @param {string} deviceId */
    revoke(deviceId) {
      if (deviceId === enrolledDevice) enrolledDevice = null;
    },
    /** @param {number} newGen @param {string} newServiceShareHex @param {string} deviceId */
    advanceGeneration(newGen, newServiceShareHex, deviceId) {
      if (newGen <= activeGeneration) {
        throw new Error('Generation must strictly increase');
      }
      activeGeneration = newGen;
      serviceShareHex = newServiceShareHex;
      enrolledDevice = deviceId;
      approvals.clear();
    },
    /**
     * @param {{
     *   sessionId: string,
     *   deviceId: string | null,
     *   generation: number,
     *   messageHex: string,
     *   deviceCommitments: string
     * }} req
     */
    openSession(req) {
      if (enrolledDevice === null || req.deviceId !== enrolledDevice) {
        return { ok: false, error: 'DEVICE_NOT_ENROLLED', signingPackage: null };
      }
      if (req.generation !== activeGeneration) {
        return { ok: false, error: 'STALE_GENERATION', signingPackage: null };
      }
      if (sessions.has(req.sessionId)) {
        return { ok: false, error: 'DUPLICATE_SESSION', signingPackage: null };
      }
      const digest = payloadDigest(req.messageHex);
      const approval = approvals.get(digest);
      if (!approval) {
        return { ok: false, error: 'PAYLOAD_NOT_APPROVED', signingPackage: null };
      }
      if (iosRequired.has(digest) && !approval.iosConfirmed) {
        return { ok: false, error: 'IOS_CONFIRMATION_REQUIRED', signingPackage: null };
      }
      const round1 = JSON.parse(wasmCore().round1_commit_single_json(serviceShareHex));
      trackNonces(round1.nonces);
      const signingPackage = wasmCore().build_signing_package_hex(req.deviceCommitments, round1.commitments, req.messageHex);
      sessions.set(req.sessionId, {
        deviceId: req.deviceId,
        generation: req.generation,
        signingPackage,
        nonces: round1.nonces
      });
      approvals.delete(digest);
      return { ok: true, error: null, signingPackage };
    },
    /** @param {string} sessionId */
    releaseRound2(sessionId) {
      const sess = sessions.get(sessionId);
      if (!sess) {
        return { ok: false, error: 'UNKNOWN_SESSION', sigShareHex: null };
      }
      if (sess.nonces === null) {
        return { ok: false, error: 'ALREADY_RELEASED', sigShareHex: null };
      }
      if (sess.deviceId !== enrolledDevice) {
        return { ok: false, error: 'REVOKED_BEFORE_CUTOFF', sigShareHex: null };
      }
      if (sess.generation !== activeGeneration) {
        return { ok: false, error: 'STALE_GENERATION', sigShareHex: null };
      }
      const nonces = sess.nonces;
      sess.nonces = null;
      const sigShareHex = wasmCore().round2_sign_single_hex(serviceShareHex, nonces, sess.signingPackage);
      return { ok: true, error: null, sigShareHex };
    }
  };
}

/**
 * Recovery dispute state machine (Obligation 6 / RECOVER-03):
 * enforces base delay, single non-renewing dispute extension, and extra factor on disputed completion.
 * @param {number} baseDelay
 * @param {number} disputeDelay
 */
function createRecoveryStateMachine(baseDelay, disputeDelay) {
  let active = false;
  let disputed = false;
  let deadline = 0;

  return {
    /** @param {number} now */
    initiate(now) {
      if (active) {
        // A restart would drop the dispute and its extra factor.
        return { ok: false, error: 'RECOVERY_ALREADY_ACTIVE', deadline, disputed };
      }
      active = true;
      disputed = false;
      deadline = now + baseDelay;
      return { ok: true, error: null, deadline, disputed };
    },
    /** @param {number} now */
    object(now) {
      if (!active) {
        return { ok: false, error: 'NO_ACTIVE_RECOVERY', deadline, disputed };
      }
      if (!disputed) {
        disputed = true;
        deadline = Math.max(deadline, now + disputeDelay);
        return { ok: true, error: null, extended: true, deadline, disputed };
      }
      // Repeated objection must NOT extend the deadline
      return { ok: true, error: null, extended: false, deadline, disputed };
    },
    /**
     * @param {number} now
     * @param {boolean} extraFactorVerified
     * @param {() => GroupJson} performRepairAndRefresh
     */
    complete(now, extraFactorVerified, performRepairAndRefresh) {
      if (!active) {
        return { ok: false, error: 'NO_ACTIVE_RECOVERY', group: null };
      }
      if (now < deadline) {
        return { ok: false, error: 'RECOVERY_DELAY_ACTIVE', group: null };
      }
      if (disputed && !extraFactorVerified) {
        return { ok: false, error: 'MISSING_DISPUTE_FACTOR', group: null };
      }
      const group = performRepairAndRefresh();
      active = false;
      return { ok: true, error: null, group };
    }
  };
}

/**
 * Extract the 32-byte (64-hex-char) secret signing_share scalar from a serialized
 * frost-ed25519 KeyPackage (134 bytes: 5B header + 32B identifier + 32B signing_share + ...).
 * @param {string} keyPkgHex
 * @returns {string}
 */
function shareSecretNeedle(keyPkgHex) {
  return keyPkgHex.slice(74, 138);
}

/**
 * Both 32-byte secret scalars (hiding and binding) of serialized SigningNonces, after a 5B header.
 * @param {string} noncesHex
 * @returns {string[]}
 */
function nonceSecretNeedles(noncesHex) {
  return [noncesHex.slice(10, 74), noncesHex.slice(74, 138)];
}

/** BLAKE2b-256 over the bytes to sign. @param {string} messageHex @returns {string} */
function payloadDigest(messageHex) {
  return wasmCore().tezos_digest_hex(messageHex);
}

/**
 * Run an operation that must fail and require the exact reason, so that a control cannot pass
 * because of an unrelated error.
 * @param {string} expected
 * @param {() => unknown} fn
 * @returns {boolean}
 */
function failsWith(expected, fn) {
  try {
    fn();
  } catch (error) {
    if (String(error) === expected) return true;
    throw new Error(`Expected "${expected}", got "${String(error)}"`);
  }
  return false;
}

/** Turn stored values, including binary data, into searchable text. @param {unknown} value @returns {unknown} */
function searchable(value) {
  if (value instanceof CryptoKey) {
    if (value.extractable) throw new Error('Extractable key in IndexedDB');
    return 'CryptoKey extractable=false';
  }
  if (value instanceof ArrayBuffer) return bytesToHex(new Uint8Array(value));
  if (ArrayBuffer.isView(value)) return bytesToHex(new Uint8Array(value.buffer, value.byteOffset, value.byteLength));
  if (value instanceof Map || value instanceof Set) return searchable(Array.from(value));
  if (Array.isArray(value)) return value.map(searchable);
  if (value !== null && typeof value === 'object') {
    return Object.fromEntries(Object.entries(value).map(([key, item]) => [key, searchable(item)]));
  }
  return value;
}

/**
 * Markup, form values, cookies, Web Storage and every field of all records in the custody database.
 * @returns {Promise<string>}
 */
async function dumpSurfaces() {
  const db = await openCustodyDb();
  /** @type {unknown[]} */
  const idb = [];
  for (const store of Array.from(db.objectStoreNames)) {
    idb.push(searchable(await idbOp(db, store, 'readonly', (handle) => handle.getAll())));
  }
  db.close();
  return JSON.stringify({
    dom: document.documentElement.outerHTML,
    fields: Array.from(document.querySelectorAll('input, textarea'), (field) =>
      field instanceof HTMLInputElement || field instanceof HTMLTextAreaElement ? field.value : ''
    ),
    cookie: document.cookie,
    localStorage: Object.entries(localStorage),
    sessionStorage: Object.entries(sessionStorage),
    idb
  });
}

/**
 * Search for a secret as hex in either case, as base64 or base64url at any alignment, and as a
 * decimal byte list.
 * @param {string} text
 * @param {string} needleHex
 * @returns {boolean}
 */
function containsSecret(text, needleHex) {
  if (text.toLowerCase().includes(needleHex)) return true;
  const bytes = hexToBytes(needleHex);
  if (text.replace(/\s/g, '').includes(Array.from(bytes).join(','))) return true;
  const base64 = text.replace(/-/g, '+').replace(/_/g, '/');
  return [0, 1, 2].some((offset) => {
    const encoded = btoa('\0'.repeat(offset) + String.fromCharCode(...bytes));
    const start = Math.ceil((offset * 8) / 6);
    const end = Math.floor(((offset + bytes.length) * 8) / 6);
    return base64.includes(encoded.slice(start, end));
  });
}

/**
 * Show that the audit can find a leak: plant a synthetic secret in several surfaces and encodings
 * and require that each one is found.
 * @returns {Promise<number>}
 */
async function auditSelfTest() {
  const secret = randomBytes(32);
  secret.set([0xfb, 0xef, 0xbe, 0xff, 0xff, 0xff]); // "++++////" in base64, "----____" in base64url
  const hex = bytesToHex(secret);
  const base64 = btoa(String.fromCharCode(1, 2, ...secret));
  const base64url = btoa(String.fromCharCode(...secret))
    .replaceAll('+', '-')
    .replaceAll('/', '_');
  const element = document.createElement('div');
  element.hidden = true;
  const input = document.createElement('input');
  document.body.append(element, input);
  const db = await openCustodyDb();
  /** @type {Array<[string, () => unknown, () => unknown]>} */
  const plants = [
    ['localStorage hex', () => localStorage.setItem('plant', hex), () => localStorage.removeItem('plant')],
    ['localStorage uppercase hex', () => localStorage.setItem('plant', hex.toUpperCase()), () => localStorage.removeItem('plant')],
    ['localStorage base64', () => localStorage.setItem('plant', base64), () => localStorage.removeItem('plant')],
    ['localStorage base64url', () => localStorage.setItem('plant', base64url), () => localStorage.removeItem('plant')],
    ['sessionStorage byte list', () => sessionStorage.setItem('plant', JSON.stringify(Array.from(secret))), () => sessionStorage.removeItem('plant')],
    ['hidden DOM text', () => (element.textContent = hex), () => (element.textContent = '')],
    ['DOM attribute', () => element.setAttribute('data-plant', hex), () => element.removeAttribute('data-plant')],
    ['input value', () => (input.value = hex), () => (input.value = '')],
    ['cookie', () => (document.cookie = `plant=${hex}`), () => (document.cookie = 'plant=; max-age=0')],
    [
      'IndexedDB DataView',
      () => idbOp(db, STORE_PRF, 'readwrite', (store) => store.put({ deviceId: 'plant', extra: new DataView(secret.buffer) })),
      () => idbOp(db, STORE_PRF, 'readwrite', (store) => store.delete('plant'))
    ],
    [
      'IndexedDB field',
      () => idbOp(db, STORE_PRF, 'readwrite', (store) => store.put({ deviceId: 'plant', extra: secret })),
      () => idbOp(db, STORE_PRF, 'readwrite', (store) => store.delete('plant'))
    ]
  ];
  for (const [name, plant, remove] of plants) {
    await plant();
    const found = containsSecret(await dumpSurfaces(), hex);
    await remove();
    if (!found) throw new Error(`Leak audit missed a planted secret: ${name}`);
  }
  element.remove();
  input.remove();
  db.close();
  if (containsSecret(await dumpSurfaces(), hex)) throw new Error('Planted secret was not removed');
  return plants.length;
}

/**
 * Phase 1: Enroll generation-1 device share into non-extractable WebCrypto + IndexedDB
 * and PRF-wrapped IndexedDB store, then return peer fixture so the runner can reload
 * the page and verify durable persistence across reloads.
 */
async function runCustodyPhase1() {
  const core = wasmCore();
  /** @type {TraceEvent[]} */
  const trace = [];
  let seq = 0;
  /** @param {string} caseId @param {string} event @param {number} generation @param {string | null} sessionId @param {string} verdict */
  const record = (caseId, event, generation, sessionId, verdict) => {
    seq += 1;
    trace.push({ seq, case_id: caseId, event, generation, session_id: sessionId, verdict });
  };

  /** @type {GroupJson} */
  const gen1 = JSON.parse(core.dkg_group_json());
  const deviceShareBytes = hexToBytes(gen1.device);

  const wrappingKey = await crypto.subtle.generateKey({ name: 'AES-GCM', length: 256 }, false, ['encrypt', 'decrypt']);
  const exportError = await assertNonExtractable(wrappingKey);

  const aad = 'acct-1|dev-1|1';
  const wrapped = await wrapShare(aad, deviceShareBytes, wrappingKey);

  const passkey = await registerPrfPasskey();
  const prfSalt = randomBytes(32);
  const prfKey = await derivePrfWrappingKey(passkey.rawId, prfSalt);
  const prfWrapped = await wrapShare(aad, deviceShareBytes, prfKey);

  const db = await openCustodyDb();
  /** @type {DeviceShareRecord} */
  const deviceRecord = {
    deviceId: 'dev-1',
    accountId: 'acct-1',
    generation: 1,
    verifyingKeyHex: gen1.verifying_key,
    wrappingKey,
    iv: wrapped.iv,
    ciphertext: wrapped.ciphertext,
    aad
  };
  await idbOp(db, STORE_DEVICE, 'readwrite', (store) => store.put(deviceRecord));

  /** @type {PrfShareRecord} */
  const prfRecord = {
    deviceId: 'dev-1',
    credentialId: passkey.rawId,
    salt: prfSalt,
    iv: prfWrapped.iv,
    ciphertext: prfWrapped.ciphertext,
    aad
  };
  await idbOp(db, STORE_PRF, 'readwrite', (store) => store.put(prfRecord));
  db.close();

  // Render public-only UI status to verify no secret leakage in DOM.
  const statusEl = document.getElementById('status');
  if (statusEl) {
    statusEl.textContent = `enrolled account=acct-1 device=dev-1 gen=1 pk=${gen1.verifying_key.slice(0, 16)}`;
  }

  record('ENROLL_STORAGE', 'DKG_ENROLL', 1, null, 'passed');

  return {
    phase1: {
      passed: true,
      device_share_bytes: deviceShareBytes.byteLength,
      webcrypto_extractable: wrappingKey.extractable,
      webcrypto_export_error: exportError,
      prf_extractable: prfKey.extractable,
      verifying_key_prefix: gen1.verifying_key.slice(0, 16)
    },
    trace,
    ephemeralPeer: {
      serviceHex: gen1.service,
      recoveryHex: gen1.recovery,
      publicPkgHex: gen1.public_key_package,
      verifyingKeyHex: gen1.verifying_key,
      deviceShareFingerprint: shareSecretNeedle(gen1.device),
      prfCredentialIdHex: bytesToHex(new Uint8Array(passkey.rawId)),
      prfSaltHex: bytesToHex(prfSalt)
    }
  };
}

/**
 * Phase 2 (after full page.reload()): Verify durable IndexedDB persistence,
 * lock/logout/tamper/replacement-passkey controls, compromise revocation & rotation,
 * cutoff race, recovery-quorum re-enrollment, adversarial cases, and zero secret leaks.
 * @param {PeerFixture} peer
 * @param {number} startSeq
 */
async function runCustodyPhase2(peer, startSeq) {
  const core = wasmCore();
  /** @type {TraceEvent[]} */
  const trace = [];
  let seq = startSeq;
  /** @param {string} caseId @param {string} event @param {number} generation @param {string | null} sessionId @param {string} verdict */
  const record = (caseId, event, generation, sessionId, verdict) => {
    seq += 1;
    trace.push({ seq, case_id: caseId, event, generation, session_id: sessionId, verdict });
  };

  /** @type {string[]} */
  const secretNeedles = [shareSecretNeedle(peer.serviceHex), shareSecretNeedle(peer.recoveryHex), peer.deviceShareFingerprint];
  /** @param {string} noncesHex */
  const trackNonces = (noncesHex) => {
    secretNeedles.push(...nonceSecretNeedles(noncesHex));
  };
  /** Round 1 for both signers in this page. @param {string} shareA @param {string} shareB @param {string} messageHex */
  const commitPair = (shareA, shareB, messageHex) => {
    const round1 = JSON.parse(core.round1_commit_pair_json(shareA, shareB, messageHex));
    trackNonces(round1.nonces_a);
    trackNonces(round1.nonces_b);
    return round1;
  };
  /** Device Round 1. Only the commitments go to the service. @param {string} shareHex */
  const commitDevice = (shareHex) => {
    const round1 = JSON.parse(core.round1_commit_single_json(shareHex));
    trackNonces(round1.nonces);
    return round1;
  };
  const plantedLeaksDetected = await auditSelfTest();
  let leakedCount = 0;
  const auditSurfaces = async () => {
    const surfaces = await dumpSurfaces();
    leakedCount += [...new Set(secretNeedles)].filter((needle) => containsSecret(surfaces, needle)).length;
  };
  await auditSurfaces();

  // --- Case 1: Post-reload IndexedDB unwrap + chain-native Solana & Tezos tz1 sign ---
  const db = await openCustodyDb();
  /** @type {DeviceShareRecord | undefined} */
  const stored = await idbOp(db, STORE_DEVICE, 'readonly', (store) => store.get('dev-1'));
  if (!stored) throw new Error('Device share record missing from IndexedDB after reload');
  const reloadExportError = await assertNonExtractable(stored.wrappingKey);
  const unwrappedBytes = await unwrapShare(stored.aad, new Uint8Array(stored.iv), stored.ciphertext, stored.wrappingKey);
  const deviceGen1Hex = bytesToHex(unwrappedBytes);
  if (shareSecretNeedle(deviceGen1Hex) !== peer.deviceShareFingerprint) {
    throw new Error('Reloaded device share fingerprint mismatch');
  }

  // Verify PRF-wrapped record also decrypts after reload with the same passkey & salt
  /** @type {PrfShareRecord | undefined} */
  const prfStored = await idbOp(db, STORE_PRF, 'readonly', (store) => store.get('dev-1'));
  if (!prfStored) throw new Error('PRF share record missing from IndexedDB after reload');
  const prfKeyReload = await derivePrfWrappingKey(prfStored.credentialId, new Uint8Array(prfStored.salt));
  const prfPlainBytes = await unwrapShare(prfStored.aad, new Uint8Array(prfStored.iv), prfStored.ciphertext, prfKeyReload);
  const prfRoundtripMatched = bytesToHex(prfPlainBytes) === deviceGen1Hex;
  if (!prfRoundtripMatched) throw new Error('PRF unwrapped share mismatch');

  const solMsgHex = bytesToHex(utf8Bytes('P3-05 browser custody: Solana transfer'));
  const solSigHex = core.sign_two_shares_hex(deviceGen1Hex, peer.serviceHex, peer.publicPkgHex, solMsgHex);
  const solValid = core.verify_solana_hex(peer.verifyingKeyHex, solMsgHex, solSigHex);
  const solMutatedRejected = !core.verify_solana_hex(peer.verifyingKeyHex, bytesToHex(utf8Bytes('P3-05 browser custody: Solana mutated')), solSigHex);

  const tzWatermarkedHex = '03' + bytesToHex(utf8Bytes('P3-05 browser custody: Tezos tz1 op'));
  const tzDigestHex = core.tezos_digest_hex(tzWatermarkedHex);
  const tzSigHex = core.sign_two_shares_hex(deviceGen1Hex, peer.serviceHex, peer.publicPkgHex, tzDigestHex);
  const tzValid = core.verify_tezos_hex(peer.verifyingKeyHex, tzWatermarkedHex, tzSigHex);
  const tzNoWatermarkRejected = !core.verify_tezos_hex(peer.verifyingKeyHex, tzWatermarkedHex.slice(2), tzSigHex);
  record('RELOAD_SIGN', 'SIGN_RELEASED', 1, 'sess-reload-1', solValid && tzValid ? 'passed' : 'failed');

  // --- Case 2: Lock, tamper controls, replacement passkey, and logout ---
  const deviceHandle = createDeviceHandle(deviceGen1Hex);
  deviceHandle.lock();
  const lockRound1 = commitPair(deviceGen1Hex, peer.serviceHex, solMsgHex);
  const lockSignAttempt = deviceHandle.signRound2('sess-locked-1', lockRound1.signing_package, lockRound1.nonces_a);
  const lockRejected = !lockSignAttempt.ok && lockSignAttempt.error === 'LOCKED';
  record('LOCK_LOGOUT', 'LOCK_ENFORCED', 1, null, lockRejected ? 'passed' : 'failed');

  /** @param {() => Promise<unknown>} fn @returns {Promise<boolean>} */
  const rejectsWithOperationError = async (fn) => {
    try {
      await fn();
      return false;
    } catch (error) {
      return error instanceof DOMException && error.name === 'OperationError';
    }
  };

  // Tamper 1: flip a ciphertext byte
  const badCipher = new Uint8Array(stored.ciphertext.slice(0));
  badCipher[0] ^= 0xff;
  const tamperedCipherRejected = await rejectsWithOperationError(() =>
    unwrapShare(stored.aad, new Uint8Array(stored.iv), badCipher.buffer, stored.wrappingKey)
  );

  // Tamper 2: flip an IV byte
  const badIv = new Uint8Array(stored.iv);
  badIv[0] ^= 0xff;
  const tamperedIvRejected = await rejectsWithOperationError(() => unwrapShare(stored.aad, badIv, stored.ciphertext, stored.wrappingKey));

  // Tamper 3: spoof generation in AAD (generation rollback/substitution)
  const tamperedAadRejected = await rejectsWithOperationError(() =>
    unwrapShare('acct-1|dev-1|2', new Uint8Array(stored.iv), stored.ciphertext, stored.wrappingKey)
  );

  // Replacement passkey: another credential or another salt gives another PRF output. This is not a
  // change of enrolled biometrics, which needs a physical device.
  const replacementPasskey = await registerPrfPasskey();
  const replacementPrfKey = await derivePrfWrappingKey(replacementPasskey.rawId, new Uint8Array(prfStored.salt));
  const replacementPasskeyRejected = await rejectsWithOperationError(() =>
    unwrapShare(prfStored.aad, new Uint8Array(prfStored.iv), prfStored.ciphertext, replacementPrfKey)
  );
  const otherSaltKey = await derivePrfWrappingKey(prfStored.credentialId, randomBytes(32));
  const otherSaltRejected = await rejectsWithOperationError(() => unwrapShare(prfStored.aad, new Uint8Array(prfStored.iv), prfStored.ciphertext, otherSaltKey));
  // Residuals: registering a replacement does not disable the first passkey, and the copy under the
  // stored CryptoKey opens without any passkey, also after lock().
  const firstPasskeyKey = await derivePrfWrappingKey(prfStored.credentialId, new Uint8Array(prfStored.salt));
  const firstPasskeyShare = await unwrapShare(prfStored.aad, new Uint8Array(prfStored.iv), prfStored.ciphertext, firstPasskeyKey);
  const firstPasskeyStillOpens = bytesToHex(firstPasskeyShare) === deviceGen1Hex;
  const lockedShare = await unwrapShare(stored.aad, new Uint8Array(stored.iv), stored.ciphertext, stored.wrappingKey);
  const lockedShareStillReadable = bytesToHex(lockedShare) === deviceGen1Hex;
  record(
    'LOCK_LOGOUT',
    'TAMPER_AND_REPLACEMENT_PASSKEY_REJECTED',
    1,
    null,
    tamperedCipherRejected && tamperedIvRejected && tamperedAadRejected && replacementPasskeyRejected && otherSaltRejected ? 'passed' : 'failed'
  );

  // Logout: wipe BOTH WebCrypto-wrapped and PRF-wrapped IndexedDB shares
  await idbOp(db, STORE_DEVICE, 'readwrite', (store) => store.delete('dev-1'));
  await idbOp(db, STORE_PRF, 'readwrite', (store) => store.delete('dev-1'));
  const afterLogoutDevice = await idbOp(db, STORE_DEVICE, 'readonly', (store) => store.get('dev-1'));
  const afterLogoutPrf = await idbOp(db, STORE_PRF, 'readonly', (store) => store.get('dev-1'));
  const logoutCleared = afterLogoutDevice === undefined && afterLogoutPrf === undefined;
  record('LOCK_LOGOUT', 'LOGOUT_WIPED', 1, null, logoutCleared ? 'passed' : 'failed');

  // --- Case 3: Single-device compromise -> revocation, FROST refresh (gen 2), stale-share rejection ---
  const stolenGen1DeviceHex = deviceGen1Hex;
  const serviceGate = createServiceGate(1, peer.serviceHex, 'dev-1', trackNonces);
  serviceGate.approve(payloadDigest(solMsgHex), false);
  serviceGate.revoke('dev-1');
  const revokedOpenResult = serviceGate.openSession({
    sessionId: 'sess-revoked-gen1',
    deviceId: 'dev-1',
    generation: 1,
    messageHex: solMsgHex,
    deviceCommitments: commitDevice(stolenGen1DeviceHex).commitments
  });
  const revokedGen1Rejected = revokedOpenResult.error === 'DEVICE_NOT_ENROLLED';
  // The stolen share must not get in under another device name or without one either.
  /** @param {string | null} deviceId @param {number} generation */
  const rejectsDevice = (deviceId, generation) =>
    serviceGate.openSession({
      sessionId: 'sess-other-device',
      deviceId,
      generation,
      messageHex: solMsgHex,
      deviceCommitments: commitDevice(stolenGen1DeviceHex).commitments
    }).error === 'DEVICE_NOT_ENROLLED';
  const otherDeviceNameRejected = rejectsDevice('dev-other', 1) && rejectsDevice(null, 1);
  record('COMPROMISE_ROTATE', 'REVOKE_DEVICE', 1, null, revokedGen1Rejected && otherDeviceNameRejected ? 'passed' : 'failed');

  /** @type {GroupJson} */
  const gen2 = JSON.parse(core.refresh_group_json(deviceGen1Hex, peer.serviceHex, peer.recoveryHex, peer.publicPkgHex, false));
  secretNeedles.push(shareSecretNeedle(gen2.device), shareSecretNeedle(gen2.service), shareSecretNeedle(gen2.recovery));
  const sameKeyAfterRotate = gen2.verifying_key === peer.verifyingKeyHex;

  // Store gen-2 encrypted device share in IndexedDB with fresh non-extractable wrapping key
  const gen2Key = await crypto.subtle.generateKey({ name: 'AES-GCM', length: 256 }, false, ['encrypt', 'decrypt']);
  await assertNonExtractable(gen2Key);
  const gen2Aad = 'acct-1|dev-1|2';
  const gen2Wrapped = await wrapShare(gen2Aad, hexToBytes(gen2.device), gen2Key);
  await idbOp(db, STORE_DEVICE, 'readwrite', (store) =>
    store.put({
      deviceId: 'dev-1',
      accountId: 'acct-1',
      generation: 2,
      verifyingKeyHex: gen2.verifying_key,
      wrappingKey: gen2Key,
      iv: gen2Wrapped.iv,
      ciphertext: gen2Wrapped.ciphertext,
      aad: gen2Aad
    })
  );
  record('COMPROMISE_ROTATE', 'BUMP_GENERATION', 2, null, sameKeyAfterRotate ? 'passed' : 'failed');

  // Policy + cryptographic stale-share rejection
  serviceGate.advanceGeneration(2, gen2.service, 'dev-1');
  let activeGeneration = 2;
  const staleOpenResult = serviceGate.openSession({
    sessionId: 'sess-stale-1',
    deviceId: 'dev-1',
    generation: 1,
    messageHex: solMsgHex,
    deviceCommitments: commitDevice(stolenGen1DeviceHex).commitments
  });
  const otherDeviceRejectedWhileEnrolled = rejectsDevice('dev-other', 2) && rejectsDevice(null, 2);
  const stalePolicyRejected = !staleOpenResult.ok && staleOpenResult.error === 'STALE_GENERATION';
  const stolenWithGen2ServiceFailed = failsWith('aggregate: Invalid signature share.', () =>
    core.sign_two_shares_hex(stolenGen1DeviceHex, gen2.service, gen2.public_key_package, solMsgHex)
  );
  const stolenWithGen2RecoveryFailed = failsWith('aggregate: Invalid signature share.', () =>
    core.sign_two_shares_hex(stolenGen1DeviceHex, gen2.recovery, gen2.public_key_package, solMsgHex)
  );
  record(
    'COMPROMISE_ROTATE',
    'STALE_SHARE_REJECTED',
    2,
    'sess-stale-1',
    stalePolicyRejected && otherDeviceRejectedWhileEnrolled && stolenWithGen2ServiceFailed && stolenWithGen2RecoveryFailed ? 'passed' : 'failed'
  );

  // Interrupted refresh must abort cleanly without breaking gen-2
  const interruptedRefreshFailed = failsWith('round3 failed: Incorrect number of packages.', () =>
    core.refresh_group_json(gen2.device, gen2.service, gen2.recovery, gen2.public_key_package, true)
  );
  // Residual: the complete old quorum still signs. Rotation protects only if one old share is erased.
  const oldQuorumSigHex = core.sign_two_shares_hex(stolenGen1DeviceHex, peer.serviceHex, peer.publicPkgHex, solMsgHex);
  const oldQuorumStillSigns = core.verify_solana_hex(gen2.verifying_key, solMsgHex, oldQuorumSigHex);
  const gen2SigHex = core.sign_two_shares_hex(gen2.device, gen2.service, gen2.public_key_package, solMsgHex);
  const gen2SignValid = core.verify_solana_hex(gen2.verifying_key, solMsgHex, gen2SigHex);
  record('COMPROMISE_ROTATE', 'INTERRUPTED_REFRESH_PRESERVED_GEN2', 2, 'sess-gen2-1', interruptedRefreshFailed && gen2SignValid ? 'passed' : 'failed');

  // --- Case 4: Revocation vs irreversible release race & concurrent sessions (Obligation 5) ---
  // The approval from before the revocation and rotation must be gone.
  const oldApprovalRejected =
    serviceGate.openSession({
      sessionId: 'sess-old-approval',
      deviceId: 'dev-1',
      generation: 2,
      messageHex: solMsgHex,
      deviceCommitments: commitDevice(gen2.device).commitments
    }).error === 'PAYLOAD_NOT_APPROVED';
  serviceGate.approve(payloadDigest(solMsgHex), false);
  // 4a: Revocation BEFORE service releases Round-2 share (submitted through ServiceSigningGate)
  const openBefore = serviceGate.openSession({
    sessionId: 'sess-race-before',
    deviceId: 'dev-1',
    generation: 2,
    messageHex: solMsgHex,
    deviceCommitments: commitDevice(gen2.device).commitments
  });
  if (!openBefore.ok) throw new Error('Expected pre-revocation session to open');
  serviceGate.revoke('dev-1');
  const releaseBeforeRes = serviceGate.releaseRound2('sess-race-before');
  const beforeCutoffBlocked = !releaseBeforeRes.ok && releaseBeforeRes.error === 'REVOKED_BEFORE_CUTOFF' && releaseBeforeRes.sigShareHex === null;
  record('CUTOFF_RACE', 'REVOKED_BEFORE_CUTOFF', 2, 'sess-race-before', beforeCutoffBlocked ? 'passed' : 'failed');

  // 4b: Revocation AFTER service already released Round-2 share (expected post-cutoff completion)
  const raceAfter = commitDevice(gen2.device);
  const serviceGateAfter = createServiceGate(2, gen2.service, 'dev-1', trackNonces);
  serviceGateAfter.approve(payloadDigest(solMsgHex), false);
  const openAfter = serviceGateAfter.openSession({
    sessionId: 'sess-race-after',
    deviceId: 'dev-1',
    generation: 2,
    messageHex: solMsgHex,
    deviceCommitments: raceAfter.commitments
  });
  if (!openAfter.ok || openAfter.signingPackage === null) throw new Error('Expected sess-race-after to open');
  const releaseAfterRes = serviceGateAfter.releaseRound2('sess-race-after');
  if (!releaseAfterRes.ok || !releaseAfterRes.sigShareHex) {
    throw new Error('Expected Round-2 share release before revocation');
  }
  const secondReleaseRejected = serviceGateAfter.releaseRound2('sess-race-after').error === 'ALREADY_RELEASED';
  // Revocation arrives AFTER service's irreversible Round-2 share release
  serviceGateAfter.revoke('dev-1');
  const devShareAfter = core.round2_sign_single_hex(gen2.device, raceAfter.nonces, openAfter.signingPackage);
  const postCutoffSig = core.aggregate_two_shares_hex(1, devShareAfter, 2, releaseAfterRes.sigShareHex, openAfter.signingPackage, gen2.public_key_package);
  const postCutoffValid = core.verify_solana_hex(gen2.verifying_key, solMsgHex, postCutoffSig);
  // Attempt a brand-new signing session after revocation through ServiceSigningGate
  const postRevokeOpenRes = serviceGateAfter.openSession({
    sessionId: 'sess-post-revoke',
    deviceId: 'dev-1',
    generation: 2,
    messageHex: solMsgHex,
    deviceCommitments: commitDevice(gen2.device).commitments
  });
  const postRevokeNewSessionRejected = !postRevokeOpenRes.ok && postRevokeOpenRes.error === 'DEVICE_NOT_ENROLLED';
  record(
    'CUTOFF_RACE',
    'POST_CUTOFF_COMPLETION_AND_SUBSEQUENT_REJECT',
    2,
    'sess-race-after',
    postCutoffValid && secondReleaseRejected && postRevokeNewSessionRejected ? 'passed' : 'failed'
  );

  // A session opened before a rotation must not be released after it, even for the re-enrolled device.
  const rotationGate = createServiceGate(1, peer.serviceHex, 'dev-1', trackNonces);
  rotationGate.approve(payloadDigest(solMsgHex), false);
  const openBeforeRotation = rotationGate.openSession({
    sessionId: 'sess-before-rotation',
    deviceId: 'dev-1',
    generation: 1,
    messageHex: solMsgHex,
    deviceCommitments: commitDevice(gen2.device).commitments
  });
  rotationGate.advanceGeneration(2, gen2.service, 'dev-1');
  const sessionFromBeforeRotationRejected = openBeforeRotation.ok && rotationGate.releaseRound2('sess-before-rotation').error === 'STALE_GENERATION';

  // 4c: Concurrent sessions + cross-session signature share replay
  const conc1 = commitPair(gen2.device, gen2.service, solMsgHex);
  const conc2 = commitPair(gen2.device, gen2.service, solMsgHex);
  const c1DevSig = core.round2_sign_single_hex(gen2.device, conc1.nonces_a, conc1.signing_package);
  const c2SvcSig = core.round2_sign_single_hex(gen2.service, conc2.nonces_b, conc2.signing_package);
  const crossSessionReplayFailed = failsWith('aggregate: Invalid signature share.', () =>
    core.aggregate_two_shares_hex(conc2.id_a, c1DevSig, conc2.id_b, c2SvcSig, conc2.signing_package, gen2.public_key_package)
  );
  record('CUTOFF_RACE', 'CROSS_SESSION_REPLAY_REJECTED', 2, 'sess-conc-2', crossSessionReplayFailed ? 'passed' : 'failed');

  // --- Case 5: Recovery delay, repeated objections, recovery-quorum re-enrollment, restore without nonces ---
  const recoverySm = createRecoveryStateMachine(2, 3);
  recoverySm.initiate(0);
  const performGen3Repair = () => {
    const repaired = core.repair_device_share_hex(gen2.service, gen2.recovery, gen2.public_key_package);
    return /** @type {GroupJson} */ (JSON.parse(core.refresh_group_json(repaired, gen2.service, gen2.recovery, gen2.public_key_package, false)));
  };

  const earlyRes = recoverySm.complete(1, false, performGen3Repair);
  const earlyAttemptAtT1Rejected = !earlyRes.ok && earlyRes.error === 'RECOVERY_DELAY_ACTIVE' && earlyRes.group === null;

  // First objection at t=1 extends deadline to max(2, 1 + 3) = 4
  const firstObj = recoverySm.object(1);
  const deadlineAfterFirstObjection = firstObj.deadline;
  const restartRejected = recoverySm.initiate(1).error === 'RECOVERY_ALREADY_ACTIVE';

  // Second objection at t=3 submitted to RecoveryStateMachine must NOT move deadline
  const secondObj = recoverySm.object(3);
  const repeatedObjectionAttempted = secondObj.ok && secondObj.extended === false;
  const deadlineAfterSecondObjection = secondObj.deadline;

  const preDisputeRes = recoverySm.complete(3, true, performGen3Repair);
  const preDisputeDeadlineRejected = !preDisputeRes.ok && preDisputeRes.error === 'RECOVERY_DELAY_ACTIVE' && preDisputeRes.group === null;

  const missingFactorRes = recoverySm.complete(4, false, performGen3Repair);
  const missingExtraFactorRejected = !missingFactorRes.ok && missingFactorRes.error === 'MISSING_DISPUTE_FACTOR' && missingFactorRes.group === null;

  // Lost device gen-2 wiped; recovery completion gated on RecoveryStateMachine at t=4 with extra factor
  await idbOp(db, STORE_DEVICE, 'readwrite', (store) => store.delete('dev-1'));
  const completeRes = recoverySm.complete(4, true, performGen3Repair);
  if (!completeRes.ok || completeRes.group === null) {
    throw new Error(`Expected disputed recovery completion to succeed, got ${completeRes.error}`);
  }
  const disputedCompletionAllowed = completeRes.ok;
  record(
    'RECOVERY_REENROLL',
    'DISPUTE_POLICY_ENFORCED',
    2,
    null,
    earlyAttemptAtT1Rejected &&
      restartRejected &&
      deadlineAfterFirstObjection === 4 &&
      deadlineAfterSecondObjection === 4 &&
      repeatedObjectionAttempted &&
      preDisputeDeadlineRejected &&
      missingExtraFactorRejected &&
      disputedCompletionAllowed
      ? 'passed'
      : 'failed'
  );

  const gen3 = completeRes.group;
  secretNeedles.push(shareSecretNeedle(gen3.device), shareSecretNeedle(gen3.service), shareSecretNeedle(gen3.recovery));
  activeGeneration = 3;

  const gen3Key = await crypto.subtle.generateKey({ name: 'AES-GCM', length: 256 }, false, ['encrypt', 'decrypt']);
  await assertNonExtractable(gen3Key);
  const gen3Aad = 'acct-1|dev-replacement|3';
  const gen3Wrapped = await wrapShare(gen3Aad, hexToBytes(gen3.device), gen3Key);
  await idbOp(db, STORE_DEVICE, 'readwrite', (store) =>
    store.put({
      deviceId: 'dev-replacement',
      accountId: 'acct-1',
      generation: 3,
      verifyingKeyHex: gen3.verifying_key,
      wrappingKey: gen3Key,
      iv: gen3Wrapped.iv,
      ciphertext: gen3Wrapped.ciphertext,
      aad: gen3Aad
    })
  );

  const gen3KeyPreserved = gen3.verifying_key === peer.verifyingKeyHex;
  const gen3SolSig = core.sign_two_shares_hex(gen3.device, gen3.service, gen3.public_key_package, solMsgHex);
  const gen3SolValid = core.verify_solana_hex(gen3.verifying_key, solMsgHex, gen3SolSig);
  const gen3TzSig = core.sign_two_shares_hex(gen3.device, gen3.service, gen3.public_key_package, tzDigestHex);
  const gen3TzValid = core.verify_tezos_hex(gen3.verifying_key, tzWatermarkedHex, gen3TzSig);

  const stolenGen2AgainstGen3Failed = failsWith('aggregate: Invalid signature share.', () =>
    core.sign_two_shares_hex(gen2.device, gen3.service, gen3.public_key_package, solMsgHex)
  );
  record(
    'RECOVERY_REENROLL',
    'REENROLLED_GEN3',
    3,
    'sess-gen3-1',
    gen3KeyPreserved && gen3SolValid && gen3TzValid && stolenGen2AgainstGen3Failed ? 'passed' : 'failed'
  );

  // Restore backup twice: actually decrypt saved IndexedDB backup record, rotate generation (3 -> 4 -> 5),
  // persist each new generation back to IndexedDB, and verify zero ephemeral nonce state.
  /** @type {DeviceShareRecord | undefined} */
  const backupSnapshotGen3 = await idbOp(db, STORE_DEVICE, 'readonly', (store) => store.get('dev-replacement'));
  const backupContainsNoNonces =
    backupSnapshotGen3 !== undefined &&
    Object.keys(backupSnapshotGen3).sort().join() === 'aad,accountId,ciphertext,deviceId,generation,iv,verifyingKeyHex,wrappingKey';
  if (!backupSnapshotGen3) {
    throw new Error('Expected gen-3 IndexedDB backup record before restore');
  }

  // Restore #1: wipe IndexedDB, recover device share by decrypting backupSnapshotGen3, refresh -> gen 4, persist gen 4
  await idbOp(db, STORE_DEVICE, 'readwrite', (store) => store.delete('dev-replacement'));
  const restoredGen3DeviceHex = bytesToHex(
    await unwrapShare(backupSnapshotGen3.aad, new Uint8Array(backupSnapshotGen3.iv), backupSnapshotGen3.ciphertext, backupSnapshotGen3.wrappingKey)
  );
  /** @type {GroupJson} */
  const gen4 = JSON.parse(core.refresh_group_json(restoredGen3DeviceHex, gen3.service, gen3.recovery, gen3.public_key_package, false));
  secretNeedles.push(shareSecretNeedle(gen4.device), shareSecretNeedle(gen4.service), shareSecretNeedle(gen4.recovery));
  const gen4Key = await crypto.subtle.generateKey({ name: 'AES-GCM', length: 256 }, false, ['encrypt', 'decrypt']);
  await assertNonExtractable(gen4Key);
  const gen4Aad = 'acct-1|dev-replacement|4';
  const gen4Wrapped = await wrapShare(gen4Aad, hexToBytes(gen4.device), gen4Key);
  await idbOp(db, STORE_DEVICE, 'readwrite', (store) =>
    store.put({
      deviceId: 'dev-replacement',
      accountId: 'acct-1',
      generation: 4,
      verifyingKeyHex: gen4.verifying_key,
      wrappingKey: gen4Key,
      iv: gen4Wrapped.iv,
      ciphertext: gen4Wrapped.ciphertext,
      aad: gen4Aad
    })
  );
  activeGeneration = 4;

  // Restore #2: export gen-4 backup from IndexedDB, wipe, decrypt backup, refresh -> gen 5, persist gen 5
  /** @type {DeviceShareRecord | undefined} */
  const backupSnapshotGen4 = await idbOp(db, STORE_DEVICE, 'readonly', (store) => store.get('dev-replacement'));
  if (!backupSnapshotGen4 || backupSnapshotGen4.generation !== 4) {
    throw new Error('Expected gen-4 IndexedDB record after first restore');
  }
  await idbOp(db, STORE_DEVICE, 'readwrite', (store) => store.delete('dev-replacement'));
  const restoredGen4DeviceHex = bytesToHex(
    await unwrapShare(backupSnapshotGen4.aad, new Uint8Array(backupSnapshotGen4.iv), backupSnapshotGen4.ciphertext, backupSnapshotGen4.wrappingKey)
  );
  record(
    'RECOVERY_REENROLL',
    'RESTORE_BUMP_GEN',
    4,
    null,
    restoredGen4DeviceHex === gen4.device && gen4.verifying_key === peer.verifyingKeyHex ? 'passed' : 'failed'
  );
  /** @type {GroupJson} */
  const gen5 = JSON.parse(core.refresh_group_json(restoredGen4DeviceHex, gen4.service, gen4.recovery, gen4.public_key_package, false));
  secretNeedles.push(shareSecretNeedle(gen5.device), shareSecretNeedle(gen5.service), shareSecretNeedle(gen5.recovery));
  const gen5Key = await crypto.subtle.generateKey({ name: 'AES-GCM', length: 256 }, false, ['encrypt', 'decrypt']);
  await assertNonExtractable(gen5Key);
  const gen5Aad = 'acct-1|dev-replacement|5';
  const gen5Wrapped = await wrapShare(gen5Aad, hexToBytes(gen5.device), gen5Key);
  await idbOp(db, STORE_DEVICE, 'readwrite', (store) =>
    store.put({
      deviceId: 'dev-replacement',
      accountId: 'acct-1',
      generation: 5,
      verifyingKeyHex: gen5.verifying_key,
      wrappingKey: gen5Key,
      iv: gen5Wrapped.iv,
      ciphertext: gen5Wrapped.ciphertext,
      aad: gen5Aad
    })
  );
  /** @type {DeviceShareRecord | undefined} */
  const persistedGen5 = await idbOp(db, STORE_DEVICE, 'readonly', (store) => store.get('dev-replacement'));
  const persistedGen5DeviceHex = persistedGen5
    ? bytesToHex(await unwrapShare(persistedGen5.aad, new Uint8Array(persistedGen5.iv), persistedGen5.ciphertext, persistedGen5.wrappingKey))
    : '';
  const storagePersistedAtGen5 = persistedGen5 !== undefined && persistedGen5.generation === 5 && persistedGen5DeviceHex === gen5.device;
  activeGeneration = 5;
  record('RECOVERY_REENROLL', 'RESTORE_BUMP_GEN', 5, null, storagePersistedAtGen5 ? 'passed' : 'failed');
  const gen3AgainstGen5Failed = failsWith('aggregate: Invalid signature share.', () =>
    core.sign_two_shares_hex(gen3.device, gen5.service, gen5.public_key_package, solMsgHex)
  );
  const gen4AgainstGen5Failed = failsWith('aggregate: Invalid signature share.', () =>
    core.sign_two_shares_hex(gen4.device, gen5.service, gen5.public_key_package, solMsgHex)
  );

  // --- Case 6: Adversarial cases (Malicious Web, Compromised Service, Combined Residual) ---
  // 6a: Malicious Web alone (submitted to honest ServiceSigningGate at gen 5)
  const advServiceGate = createServiceGate(5, gen5.service, 'dev-replacement', trackNonces);
  const approvedMsgHex = bytesToHex(utf8Bytes('send 1 SOL to alice'));
  const highExposureMsgHex = bytesToHex(utf8Bytes('send 50 SOL to alice'));
  const mutatedMsgHex = bytesToHex(utf8Bytes('send 1 SOL to mallory'));
  advServiceGate.approve(payloadDigest(approvedMsgHex), false);
  advServiceGate.approve(payloadDigest(highExposureMsgHex), true);
  /** @param {string} sessionId @param {string} messageHex */
  const requestAsWeb = (sessionId, messageHex) => {
    const round1 = commitDevice(gen5.device);
    const open = advServiceGate.openSession({
      sessionId,
      deviceId: 'dev-replacement',
      generation: 5,
      messageHex,
      deviceCommitments: round1.commitments
    });
    if (!open.ok || open.signingPackage === null) return { error: open.error, valid: false };
    const release = advServiceGate.releaseRound2(sessionId);
    if (!release.ok || release.sigShareHex === null) return { error: release.error, valid: false };
    const deviceSigShare = core.round2_sign_single_hex(gen5.device, round1.nonces, open.signingPackage);
    const signature = core.aggregate_two_shares_hex(1, deviceSigShare, 2, release.sigShareHex, open.signingPackage, gen5.public_key_package);
    return { error: null, valid: core.verify_solana_hex(gen5.verifying_key, messageHex, signature) };
  };
  const approvedPayloadSigned = requestAsWeb('sess-adv-control', approvedMsgHex).valid;
  const usedApprovalRejected = requestAsWeb('sess-adv-reuse', approvedMsgHex).error === 'PAYLOAD_NOT_APPROVED';
  const unapprovedPayloadRejected = requestAsWeb('sess-adv-web-mutated', mutatedMsgHex).error === 'PAYLOAD_NOT_APPROVED';
  // Neither a second approval without the iOS requirement nor an iOS confirmation of another payload may unlock this one.
  advServiceGate.approve(payloadDigest(highExposureMsgHex), false);
  advServiceGate.approve(payloadDigest(approvedMsgHex), true);
  advServiceGate.confirmOnIos(payloadDigest(approvedMsgHex));
  const highExposureWithoutIosRejected = requestAsWeb('sess-adv-web-no-ios', highExposureMsgHex).error === 'IOS_CONFIRMATION_REQUIRED';
  advServiceGate.confirmOnIos(payloadDigest(highExposureMsgHex));
  const highExposureWithIosSigned = requestAsWeb('sess-adv-ios-control', highExposureMsgHex).valid;
  // The requirement stays after the approval is used up.
  advServiceGate.approve(payloadDigest(highExposureMsgHex), false);
  const iosStillRequiredAfterUse = requestAsWeb('sess-adv-ios-again', highExposureMsgHex).error === 'IOS_CONFIRMATION_REQUIRED';
  // This payload is approved again, but its session ID was used before.
  const reusedSessionRejected = requestAsWeb('sess-adv-control', approvedMsgHex).error === 'DUPLICATE_SESSION';
  record(
    'ADVERSARIAL',
    'MALICIOUS_WEB_REJECTED_BY_HONEST_SERVICE',
    5,
    'sess-adv-web',
    approvedPayloadSigned &&
      usedApprovalRejected &&
      reusedSessionRejected &&
      unapprovedPayloadRejected &&
      highExposureWithoutIosRejected &&
      highExposureWithIosSigned &&
      iosStillRequiredAfterUse
      ? 'passed'
      : 'failed'
  );

  // 6b: Compromised Service alone (honest Device)
  const serviceAloneFailed = failsWith('round2 sign: Incorrect number of commitments.', () =>
    core.sign_single_share_hex(gen5.service, gen5.public_key_package, solMsgHex)
  );
  const honestMsgHex = bytesToHex(utf8Bytes('approved transfer 1 SOL'));
  const evilMsgHex = bytesToHex(utf8Bytes('substituted transfer 99 SOL'));
  const advR1 = commitPair(gen5.device, gen5.service, honestMsgHex);
  const advEvilR1 = commitPair(gen5.device, gen5.service, evilMsgHex);
  const honestDevShare = core.round2_sign_single_hex(gen5.device, advR1.nonces_a, advR1.signing_package);
  const evilSvcShare = core.round2_sign_single_hex(gen5.service, advEvilR1.nonces_b, advEvilR1.signing_package);
  const serviceMsgSubstitutionFailed = failsWith('aggregate: Invalid signature share.', () =>
    core.aggregate_two_shares_hex(advEvilR1.id_a, honestDevShare, advEvilR1.id_b, evilSvcShare, advEvilR1.signing_package, gen5.public_key_package)
  );
  record('ADVERSARIAL', 'COMPROMISED_SERVICE_ALONE_BLOCKED', 5, 'sess-adv-svc', serviceAloneFailed && serviceMsgSubstitutionFailed ? 'passed' : 'failed');

  // 6c: Combined Malicious Web + Compromised Service (named residual: Q-01 / Obligation 15(b) / R-22)
  const colludingSig = core.sign_two_shares_hex(gen5.device, gen5.service, gen5.public_key_package, evilMsgHex);
  const combinedResidualDemonstrated = core.verify_solana_hex(gen5.verifying_key, evilMsgHex, colludingSig);
  record('ADVERSARIAL', 'COMBINED_WEB_AND_SERVICE_RESIDUAL_R22', 5, 'sess-adv-combined', combinedResidualDemonstrated ? 'expected_residual' : 'failed');

  // --- Case 7: Secret-leakage audit across DOM, cookies, Web Storage and all IndexedDB records ---
  // The runner searches the trace and the report. Audit once before the status text changes.
  await auditSurfaces();
  const statusEl = document.getElementById('status');
  if (statusEl) {
    statusEl.textContent = `active account=acct-1 device=dev-replacement gen=${activeGeneration} pk=${gen5.verifying_key.slice(0, 16)}`;
  }
  db.close();
  await auditSurfaces();
  const uniqueNeedles = [...new Set(secretNeedles)];
  record('SECRET_AUDIT', 'ZERO_LEAK_CHECK', 5, null, leakedCount === 0 ? 'passed' : 'failed');

  return {
    cases: {
      reload_unwrap_and_sign: {
        passed: reloadExportError === 'InvalidAccessError' && prfRoundtripMatched && solValid && solMutatedRejected && tzValid && tzNoWatermarkRejected,
        reload_export_error: reloadExportError,
        prf_roundtrip_matched: prfRoundtripMatched,
        solana_verified: solValid,
        solana_mutated_rejected: solMutatedRejected,
        tezos_tz1_verified: tzValid,
        tezos_missing_watermark_rejected: tzNoWatermarkRejected
      },
      lock_logout_tamper_and_replacement_passkey: {
        passed:
          lockRejected &&
          tamperedCipherRejected &&
          tamperedIvRejected &&
          tamperedAadRejected &&
          replacementPasskeyRejected &&
          otherSaltRejected &&
          firstPasskeyStillOpens &&
          lockedShareStillReadable &&
          logoutCleared,
        lock_rejected: lockRejected,
        tampered_ciphertext_rejected: tamperedCipherRejected,
        tampered_iv_rejected: tamperedIvRejected,
        tampered_aad_rejected: tamperedAadRejected,
        replacement_passkey_rejected: replacementPasskeyRejected,
        other_prf_salt_rejected: otherSaltRejected,
        residual_first_passkey_still_opens_share: firstPasskeyStillOpens,
        residual_share_readable_from_indexeddb_after_lock: lockedShareStillReadable,
        logout_cleared_indexeddb: logoutCleared
      },
      single_device_compromise_and_rotation: {
        passed:
          sameKeyAfterRotate &&
          revokedGen1Rejected &&
          otherDeviceNameRejected &&
          otherDeviceRejectedWhileEnrolled &&
          stalePolicyRejected &&
          stolenWithGen2ServiceFailed &&
          stolenWithGen2RecoveryFailed &&
          interruptedRefreshFailed &&
          oldQuorumStillSigns &&
          gen2SignValid,
        verifying_key_preserved: sameKeyAfterRotate,
        revoked_gen1_policy_rejected: revokedGen1Rejected,
        stolen_share_under_other_device_name_rejected: otherDeviceNameRejected,
        other_device_rejected_while_one_is_enrolled: otherDeviceRejectedWhileEnrolled,
        residual_unerased_old_quorum_still_signs: oldQuorumStillSigns,
        stale_generation_policy_rejected: stalePolicyRejected,
        stolen_gen1_with_gen2_service_rejected: stolenWithGen2ServiceFailed,
        stolen_gen1_with_gen2_recovery_rejected: stolenWithGen2RecoveryFailed,
        interrupted_refresh_aborted: interruptedRefreshFailed,
        gen2_sign_verified: gen2SignValid
      },
      revocation_cutoff_race_and_concurrency: {
        passed:
          oldApprovalRejected &&
          beforeCutoffBlocked &&
          postCutoffValid &&
          secondReleaseRejected &&
          postRevokeNewSessionRejected &&
          sessionFromBeforeRotationRejected &&
          crossSessionReplayFailed,
        approval_from_before_rotation_rejected: oldApprovalRejected,
        session_from_before_rotation_rejected: sessionFromBeforeRotationRejected,
        revoked_before_cutoff_blocked: beforeCutoffBlocked,
        released_before_revoke_completed_single_sig: postCutoffValid,
        second_release_rejected: secondReleaseRejected,
        post_revoke_new_session_rejected: postRevokeNewSessionRejected,
        cross_session_replay_rejected: crossSessionReplayFailed
      },
      recovery_quorum_reenrollment_and_restore: {
        passed:
          earlyAttemptAtT1Rejected &&
          restartRejected &&
          deadlineAfterFirstObjection === 4 &&
          deadlineAfterSecondObjection === 4 &&
          preDisputeDeadlineRejected &&
          missingExtraFactorRejected &&
          disputedCompletionAllowed &&
          gen3KeyPreserved &&
          gen3SolValid &&
          gen3TzValid &&
          stolenGen2AgainstGen3Failed &&
          backupContainsNoNonces &&
          storagePersistedAtGen5 &&
          gen3AgainstGen5Failed &&
          gen4AgainstGen5Failed,
        early_recovery_rejected: earlyAttemptAtT1Rejected,
        restart_during_dispute_rejected: restartRejected,
        dispute_deadline_after_first_objection: deadlineAfterFirstObjection,
        dispute_deadline_after_repeat_objection: deadlineAfterSecondObjection,
        missing_dispute_factor_rejected: missingExtraFactorRejected,
        verifying_key_preserved_after_reenroll: gen3KeyPreserved,
        gen3_solana_verified: gen3SolValid,
        gen3_tezos_tz1_verified: gen3TzValid,
        stolen_gen2_against_gen3_rejected: stolenGen2AgainstGen3Failed,
        backup_contains_no_ephemeral_nonces: backupContainsNoNonces,
        storage_persisted_at_gen5: storagePersistedAtGen5,
        double_restore_generations: [3, 4, 5],
        gen3_and_gen4_rejected_after_gen5: gen3AgainstGen5Failed && gen4AgainstGen5Failed
      },
      adversarial_malicious_web_and_compromised_service: {
        passed:
          approvedPayloadSigned &&
          usedApprovalRejected &&
          reusedSessionRejected &&
          unapprovedPayloadRejected &&
          highExposureWithoutIosRejected &&
          highExposureWithIosSigned &&
          iosStillRequiredAfterUse &&
          serviceAloneFailed &&
          serviceMsgSubstitutionFailed &&
          combinedResidualDemonstrated,
        approved_payload_signed: approvedPayloadSigned,
        used_approval_rejected: usedApprovalRejected,
        reused_session_rejected: reusedSessionRejected,
        malicious_web_unapproved_payload_rejected: unapprovedPayloadRejected,
        malicious_web_missing_ios_rejected: highExposureWithoutIosRejected,
        ios_confirmed_payload_signed: highExposureWithIosSigned,
        ios_still_required_after_use: iosStillRequiredAfterUse,
        compromised_service_alone_rejected: serviceAloneFailed,
        compromised_service_msg_substitution_rejected: serviceMsgSubstitutionFailed,
        combined_web_and_service_residual_r22_demonstrated: combinedResidualDemonstrated
      },
      secret_leakage_audit: {
        passed: leakedCount === 0,
        planted_leaks_detected: plantedLeaksDetected,
        secret_needles_checked: uniqueNeedles.length,
        leaked_count: leakedCount
      }
    },
    trace,
    ephemeralNeedles: uniqueNeedles
  };
}
