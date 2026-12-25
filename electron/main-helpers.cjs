'use strict';

// Longest plain backend call is POST /config/test on NVIDIA:
// 270 s NVIDIA_REQUEST_DEADLINE + up to 30 s native answer validation (timeout=25, wait=5) = 300 s.
const BACKEND_TIMEOUT_MS = 310_000;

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

module.exports = {
  BACKEND_TIMEOUT_MS,
  sendToWindow,
  safeExternalLink,
  parseCallbackUrl,
  waitForBackendHealth,
  restoreAccountSession,
  fetchWithBackendTimeout,
  createFatalErrorHandler,
};
