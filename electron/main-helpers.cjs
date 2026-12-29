'use strict';

const fs = require('node:fs');
const os = require('node:os');
const path = require('node:path');
const readline = require('node:readline');
const { types } = require('node:util');

// Longest plain backend call is POST /config/test on NVIDIA:
// 270 s NVIDIA_REQUEST_DEADLINE + up to 30 s native answer validation (timeout=25, wait=5) = 300 s.
const BACKEND_TIMEOUT_MS = 310_000;
const PUBLIK_SUBJECT_RE = /^publik-[a-f0-9]{32}$/;
const DEFAULT_CLOUD_HISTORY_URL = 'https://br-small-mode-bejjy4h3-bioezhistory.compute.c-9.us-east-2.aws.neon.tech';
const OPENROUTER_CALLBACK_HEADERS = Object.freeze({
  'Cache-Control': 'no-store',
  'Referrer-Policy': 'no-referrer',
  'X-Content-Type-Options': 'nosniff',
  'Content-Security-Policy': "default-src 'none'; style-src 'unsafe-inline'; font-src data:; base-uri 'none'; form-action 'none'; frame-ancestors 'none'",
});

function isKnownPublikSubject(subject) {
  return typeof subject === 'string' && PUBLIK_SUBJECT_RE.test(subject);
}

function realpathOrAncestors(targetPath) {
  const abs = path.resolve(targetPath);
  const realpath = fs.realpathSync.native || fs.realpathSync;
  try {
    return realpath(abs);
  } catch {}
  const parent = path.dirname(abs);
  if (parent === abs) return abs;
  return path.join(realpathOrAncestors(parent), path.basename(abs));
}

function isIsolatedTempProfile(profileEnv, tmpDir = os.tmpdir()) {
  if (typeof profileEnv !== 'string' || !profileEnv.trim()) return false;
  const root = realpathOrAncestors(tmpDir);
  const target = realpathOrAncestors(profileEnv);
  const rel = path.relative(root, target);
  return !!rel && !rel.startsWith('..') && !path.isAbsolute(rel);
}

function allowSkipSignIn(env = process.env, isPackaged = false, tmpDir = os.tmpdir()) {
  if (env?.BIOEZ_TEST_SKIP_PUBLIK !== '1') return false;
  if (!isPackaged) return true;
  return env.BIOEZ_SESSION_ONLY === '1' && isIsolatedTempProfile(env.BIOEZ_PROFILE, tmpDir);
}

function allowTestSignInOverride(env = process.env, isPackaged = false) {
  return !isPackaged && !!env?.BIOEZ_TEST_SIGN_IN;
}

function allowPublikSelfTest(env = process.env, _isPackaged = false) {
  return env?.PUBLIK_SELF_TEST === '1';
}

function resolveCloudHistoryEndpoint(env = process.env, isPackaged = false) {
  const raw = env?.BIOEZ_CLOUD_HISTORY_URL;
  if (raw !== undefined && String(raw).trim() === '') return '';
  if (isPackaged) return DEFAULT_CLOUD_HISTORY_URL;
  return String(raw ?? DEFAULT_CLOUD_HISTORY_URL).trim().replace(/\/+$/, '');
}

function buildBackendEnv(baseEnv, { isPackaged, token, dataDir, cloudHistoryEndpoint }) {
  return {
    ...baseEnv,
    ...(isPackaged
      ? {
          BIOEZ_EVAL_CAPTURE: '',
          BIOEZ_CREDENTIALS_FILE: '',
          BIOEZ_MODEL_DECISIONS: '',
          BIOEZ_PRIMER3_DIR: '',
          BIOEZ_ASSETS_MANIFEST: '',
        }
      : (baseEnv?.BIOEZ_PROFILE ? {} : { BIOEZ_EVAL_CAPTURE: '' })),
    BIOEZ_CLOUD_HISTORY_URL: cloudHistoryEndpoint,
    BIOEZ_TOKEN: token,
    BIOEZ_DATA_DIR: dataDir,
    PYTHONUNBUFFERED: '1',
  };
}

async function restoreReturningPublikAccount({
  savedAccount,
  hasAppToken,
  allowSelfTest = false,
  ensureSignedIn,
  toHistorySession,
  waitForBackend,
  openHistory,
  matchService,
  writeAccount,
  setPublikState,
}) {
  if (hasAppToken || allowSelfTest) {
    try {
      const publikSession = await ensureSignedIn();
      await waitForBackend();
      const session = toHistorySession(publikSession);
      if (!session) throw new Error('No Publik session.');
      const { subject, token, key_hash } = session;
      await openHistory(subject, token);
      setPublikState({ verified: true, locked: false });
      await matchService('publik');
      await writeAccount({ method: 'publik', subject, key_hash });
      return { opened: true, subject };
    } catch {
      // Fall through to locked local history if this account is known.
    }
  }
  setPublikState({ verified: false, locked: true });
  const subject = savedAccount?.subject;
  if (!isKnownPublikSubject(subject)) {
    return { opened: false, subject: null };
  }
  try {
    await waitForBackend();
    await openHistory(subject, '');
    return { opened: true, subject };
  } catch {
    return { opened: false, subject: null };
  }
}

// Swap a renewable session for a new token, then for this computer's own long-lasting one.
async function renewIdentity(identity, { refresh, register }) {
  const next = await refresh(identity.cookie);
  if (next.subject !== identity.subject) throw Object.assign(new Error('Your session changed.'), { code: 'SESSION_ENDED' });
  return register({ ...identity, token: next.token, expires: next.expires, cookie: next.cookie, backup: false });
}

// The saved sign-in to start with, or null when the person has to sign in again. Being offline is not a reason to.
async function restoreIdentity(saved, { refresh, register, now = Date.now() }) {
  if (saved.expires > now) return saved;
  if (!saved.cookie) return null;
  try { return await renewIdentity(saved, { refresh, register }); }
  catch (error) { return error?.code === 'SESSION_ENDED' ? null : { ...saved, backup: false }; }
}

function resolveActiveAccountMethod({ savedAccount, googleIdentity, openAccount, skipGate = false, now = Date.now() }) {
  const method = savedAccount?.method;
  if (method === 'google' || method === 'email') {
    // A session that can still be renewed counts, for example while the computer is offline.
    return googleIdentity?.expires > now || googleIdentity?.cookie ? method : null;
  }
  if (method === 'publik') {
    if (skipGate) return 'publik';
    return isKnownPublikSubject(openAccount?.subject) ? 'publik' : null;
  }
  return null;
}

function sendToWindow(win, channel, payload) {
  if (!win || win.isDestroyed()) return false;
  win.webContents.send(channel, payload);
  return true;
}

function safeExternalLink(url, allowedHosts) {
  try {
    const target = new URL(String(url));
    if (target.protocol === 'mailto:' || (target.protocol === 'https:' && allowedHosts.includes(target.hostname))) {
      return target.href;
    }
  } catch {}
  return null;
}

function parseCallbackUrl(rawUrl) {
  try {
    return new URL(String(rawUrl || '/'), 'http://localhost');
  } catch {
    return null;
  }
}

function waitForBackendReady({
  stdout,
  service,
  timeoutMs = 60_000,
  isCurrent = () => true,
  onTimeout,
}) {
  return new Promise((resolve, reject) => {
    let settled = false;
    const rl = readline.createInterface({ input: stdout, crlfDelay: Infinity });
    const cleanup = drain => {
      clearTimeout(timeout);
      rl.removeAllListeners();
      rl.close();
      service.off?.('error', onError);
      service.off?.('exit', onExit);
      // Keep draining stdout after readiness so later child logs can never stall on a full pipe.
      if (drain) stdout.resume?.();
    };
    const finish = (err, value) => {
      if (settled) return;
      settled = true;
      cleanup(!err);
      if (err) reject(err);
      else resolve(value);
    };
    const onError = error => finish(error);
    const onExit = () => finish(new Error('The biology backend exited during startup. Run npm run setup.'));
    const timeout = setTimeout(() => {
      onTimeout?.();
      try { service.kill?.(); } catch {}
      finish(new Error('The biology backend did not start within 60 seconds.'));
    }, timeoutMs);
    rl.on('line', line => {
      if (!isCurrent()) {
        finish(new Error('The biology service restarted during startup.'));
        return;
      }
      try {
        const data = JSON.parse(line);
        if (data && data.ready && Number.isInteger(data.port) && data.port > 0 && data.port < 65536) {
          finish(null, { service, port: data.port, url: `http://127.0.0.1:${data.port}` });
        }
      } catch {
        /* Non-protocol output is ignored. */
      }
    });
    service.once('error', onError);
    service.once('exit', onExit);
  });
}

async function waitForBackendHealth({
  baseURL,
  token,
  fetchImpl = fetch,
  attempts = 100,
  delayMs = 100,
  requestTimeoutMs = 2000,
  isStale,
  onTimeout,
}) {
  for (let attempt = 0; attempt < attempts; attempt++) {
    if (isStale?.()) throw new Error('The biology service restarted during startup.');
    try {
      const response = await fetchImpl(baseURL + '/health', {
        headers: { Authorization: `Bearer ${token}` },
        signal: AbortSignal.timeout(requestTimeoutMs),
      });
      if (isStale?.()) throw new Error('The biology service restarted during startup.');
      if (response.ok) return;
    } catch {
      if (isStale?.()) throw new Error('The biology service restarted during startup.');
    }
    if (attempt + 1 < attempts && delayMs > 0) {
      await new Promise(resolve => setTimeout(resolve, delayMs));
    }
  }
  if (isStale?.()) throw new Error('The biology service restarted during startup.');
  onTimeout?.();
  throw new Error('The biology service failed its startup health check.');
}

async function restoreAccountSession(openAccount, { openHistory, startBackup }) {
  if (!openAccount) return;
  const { subject, cloudToken } = openAccount;
  openAccount.backingUp = false;
  await openHistory(subject, cloudToken);
  await startBackup();
}

async function fetchWithBackendTimeout({
  url,
  method,
  token,
  body,
  signal,
  timeoutMs = BACKEND_TIMEOUT_MS,
  fetchImpl = fetch,
}) {
  let response;
  try {
    response = await fetchImpl(url, {
      method,
      headers: { Authorization: `Bearer ${token}`, 'Content-Type': 'application/json' },
      body: body === undefined ? undefined : JSON.stringify(body),
      signal: signal ?? AbortSignal.timeout(timeoutMs),
    });
  } catch (error) {
    if (!signal && error?.name === 'TimeoutError') {
      throw new Error('The local biology service took too long to respond. Try again.');
    }
    throw error;
  }
  if (!response.ok) {
    const data = await response.json().catch(() => ({}));
    throw new Error(
      typeof data.detail === 'string'
        ? data.detail
        : response.status === 422
          ? 'The question or attachment could not be accepted. Use a shorter question and supported images.'
          : `Request failed (${response.status}).`
    );
  }
  return response;
}

function createFatalErrorHandler({ onCleanup, showErrorBox, exit }) {
  let handled = false;
  return () => {
    if (handled) return;
    handled = true;
    try { onCleanup?.(); } catch {}
    try {
      showErrorBox(
        'BioEZ encountered an unexpected error',
        'BioEZ ran into an unexpected error and needs to close. Your saved chats are safe. Reopen BioEZ to continue.'
      );
    } catch {}
    exit(1);
  };
}

const SAFE_ERROR_TOKEN_RE = /^[A-Za-z0-9_-]{1,64}$/;

function createUnhandledRejectionHandler({ log } = {}) {
  const writeLine = typeof log === 'function'
    ? log
    : line => { fs.writeSync(2, `${line}\n`); };
  return reason => {
    let summary = 'non-error';
    try {
      const isError = reason instanceof Error || types.isNativeError(reason);
      if (isError) {
        let name = 'Error';
        try {
          if (typeof reason.name === 'string' && SAFE_ERROR_TOKEN_RE.test(reason.name)) {
            name = reason.name;
          }
        } catch {}
        let code = '';
        try {
          if (typeof reason.code === 'string' || typeof reason.code === 'number') {
            const rawCode = String(reason.code);
            if (SAFE_ERROR_TOKEN_RE.test(rawCode)) code = rawCode;
          }
        } catch {}
        summary = code ? `${name} ${code}` : name;
      }
    } catch {}
    try {
      writeLine(`bioez: unhandledRejection (${summary})`);
    } catch {}
  };
}

module.exports = {
  BACKEND_TIMEOUT_MS,
  DEFAULT_CLOUD_HISTORY_URL,
  OPENROUTER_CALLBACK_HEADERS,
  isKnownPublikSubject,
  isIsolatedTempProfile,
  allowSkipSignIn,
  allowTestSignInOverride,
  allowPublikSelfTest,
  resolveCloudHistoryEndpoint,
  buildBackendEnv,
  restoreReturningPublikAccount,
  renewIdentity,
  restoreIdentity,
  resolveActiveAccountMethod,
  sendToWindow,
  safeExternalLink,
  parseCallbackUrl,
  waitForBackendReady,
  waitForBackendHealth,
  restoreAccountSession,
  fetchWithBackendTimeout,
  createFatalErrorHandler,
  createUnhandledRejectionHandler,
};
