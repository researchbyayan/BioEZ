'use strict';

const { randomBytes, timingSafeEqual } = require('node:crypto');
const fs = require('node:fs');
const http = require('node:http');
const { writeAtomicSync } = require('./atomic-write.cjs');

const DEFAULT_TRIAL_URL = 'https://labezhq.onrender.com/bioez/api/trial';
const TRIAL_USES = 5;
const TRIAL_EXHAUSTED_MESSAGE = 'You have used today’s free questions. Sign in and connect your own AI service, or come back tomorrow.';
const MAX_REQUEST_BYTES = 24 * 1024 * 1024;
const MAX_TRIAL_MESSAGES = 32;
const DAY_RE = /^\d{4}-\d{2}-\d{2}$/;

function resolveTrialUrl(env = process.env, isPackaged = false) {
  const raw = env?.BIOEZ_TRIAL_URL;
  if (raw !== undefined) {
    const trimmed = String(raw).trim();
    const lowered = trimmed.toLowerCase();
    if (!trimmed || lowered === 'off' || lowered === '0' || lowered === 'false') return '';
    if (isPackaged) return DEFAULT_TRIAL_URL;
    try {
      const parsed = new URL(trimmed);
      const local = parsed.hostname === '127.0.0.1' || parsed.hostname === 'localhost' || parsed.hostname === '::1';
      if ((parsed.protocol === 'https:' || (local && parsed.protocol === 'http:')) && !parsed.username && !parsed.password) {
        return trimmed.replace(/\/+$/, '');
      }
    } catch {}
    return '';
  }
  return DEFAULT_TRIAL_URL;
}

function isTrialShimConfig(config) {
  return !!(
    config &&
    config.provider === 'compatible' &&
    config.model === 'Free Trial' &&
    typeof config.endpoint === 'string' &&
    /^http:\/\/127\.0\.0\.1:\d+\/v1\/?$/.test(config.endpoint)
  );
}

function extractTrialRequest(body) {
  const rawMessages = Array.isArray(body?.messages) ? body.messages : [];
  const systemParts = [];
  const messages = [];

  for (const item of rawMessages) {
    if (!item || typeof item !== 'object') continue;
    const role = item.role;
    const content = item.content;
    if (role === 'system') {
      if (typeof content === 'string' && content) {
        systemParts.push(content);
      } else if (Array.isArray(content)) {
        for (const part of content) {
          if (part && typeof part === 'object' && part.type === 'text' && typeof part.text === 'string' && part.text) {
            systemParts.push(part.text);
          }
        }
      }
      continue;
    }
    if (role !== 'user' && role !== 'assistant') continue;
    if (typeof content === 'string') {
      messages.push({ role, content });
    } else if (Array.isArray(content)) {
      const parts = [];
      for (const part of content) {
        if (!part || typeof part !== 'object') continue;
        if (part.type === 'text' && typeof part.text === 'string') {
          parts.push({ type: 'text', text: part.text });
        } else if (part.type === 'image_url') {
          const url = typeof part.image_url === 'string' ? part.image_url : part.image_url?.url;
          if (typeof url === 'string' && url) {
            parts.push({ type: 'image_url', image_url: { url } });
          }
        }
      }
      if (parts.length) messages.push({ role, content: parts });
    } else if (content && typeof content === 'object') {
      messages.push({ role, content });
    }
  }

  const capped = messages.length > MAX_TRIAL_MESSAGES ? messages.slice(-MAX_TRIAL_MESSAGES) : messages;
  const system = systemParts.length ? systemParts.join('\n\n') : null;
  return { messages: capped, system };
}

function bearerMatches(header, expectedToken) {
  if (typeof header !== 'string' || !header.startsWith('Bearer ')) return false;
  const actual = Buffer.from(header.slice(7));
  const expected = Buffer.from(expectedToken);
  return actual.length === expected.length && timingSafeEqual(actual, expected);
}

function readJsonBody(req, maxBytes = MAX_REQUEST_BYTES) {
  return new Promise((resolve, reject) => {
    const chunks = [];
    let total = 0;
    let finished = false;
    req.on('data', chunk => {
      if (finished) return;
      total += chunk.length;
      if (total > maxBytes) {
        finished = true;
        reject(Object.assign(new Error('Request payload too large.'), { statusCode: 413 }));
        req.destroy();
        return;
      }
      chunks.push(chunk);
    });
    req.on('end', () => {
      if (finished) return;
      finished = true;
      try {
        resolve(JSON.parse(Buffer.concat(chunks).toString('utf8')));
      } catch {
        reject(Object.assign(new Error('Invalid JSON payload.'), { statusCode: 400 }));
      }
    });
    req.on('error', err => {
      if (finished) return;
      finished = true;
      reject(err);
    });
  });
}

function createTrialClient({
  stateFile,
  baseUrl = DEFAULT_TRIAL_URL,
  uses = TRIAL_USES,
  now = () => Date.now(),
  fetchImpl = fetch,
  timeoutMs = 180_000,
} = {}) {
  const normalizedBaseUrl = String(baseUrl || '').trim().replace(/\/+$/, '');
  const shimToken = randomBytes(32).toString('hex');
  let sessionStarted = false;
  let lastError = '';
  let cachedState = null;
  let server = null;
  let serverPromise = null;
  let serverPort = 0;

  function todayUtc() {
    return new Date(now()).toISOString().slice(0, 10);
  }

  function clampUsed(value) {
    if (!Number.isInteger(value) || value < 0) return 0;
    return Math.min(uses, value);
  }

  function readPersistedRaw() {
    if (!stateFile) return null;
    try {
      const parsed = JSON.parse(fs.readFileSync(stateFile, 'utf8'));
      if (!parsed || typeof parsed !== 'object') return null;
      return {
        day: typeof parsed.day === 'string' && DAY_RE.test(parsed.day) ? parsed.day : '',
        used: clampUsed(parsed.used),
        token: typeof parsed.token === 'string' ? parsed.token : '',
      };
    } catch {
      return null;
    }
  }

  function persistState(state) {
    cachedState = { day: state.day, used: clampUsed(state.used), token: state.token || '' };
    if (!stateFile) return;
    try {
      writeAtomicSync(stateFile, JSON.stringify(cachedState), { mode: 0o600 });
    } catch {
      // Keep updated state in memory if the disk write fails transiently.
    }
  }

  function localState() {
    const today = todayUtc();
    const raw = cachedState || readPersistedRaw();
    if (!raw) {
      return { day: today, used: 0, token: '' };
    }
    if (raw.day !== today) {
      return { day: today, used: 0, token: raw.token || '' };
    }
    return { day: today, used: clampUsed(raw.used), token: raw.token || '' };
  }

  function applyServerState({ left, day, token } = {}) {
    const current = localState();
    const today = todayUtc();
    const nextDay = typeof day === 'string' && DAY_RE.test(day) ? day : today;
    let nextUsed = current.used;
    if (typeof left === 'number' && Number.isFinite(left)) {
      const clampedLeft = Math.max(0, Math.min(uses, Math.trunc(left)));
      nextUsed = nextDay === today ? uses - clampedLeft : 0;
    } else if (nextDay !== current.day) {
      nextUsed = 0;
    }
    const nextToken = typeof token === 'string' && token ? token : current.token;
    persistState({ day: nextDay, used: nextUsed, token: nextToken });
  }

  function left() {
    return Math.max(0, uses - localState().used);
  }

  function started() {
    return sessionStarted || localState().used > 0;
  }

  function markStarted() {
    sessionStarted = true;
  }

  function takeLastError() {
    const value = lastError;
    lastError = '';
    return value;
  }

  function sendJson(res, statusCode, payload) {
    if (res.writableEnded) return;
    res.writeHead(statusCode, {
      'Content-Type': 'application/json; charset=utf-8',
      'Cache-Control': 'no-store',
    });
    res.end(JSON.stringify(payload));
  }

  async function handleCompletion(req, res) {
    if (req.method !== 'POST' || req.url !== '/v1/chat/completions') {
      sendJson(res, 404, { error: { message: 'Not found.' } });
      return;
    }
    if (!bearerMatches(req.headers.authorization, shimToken)) {
      sendJson(res, 401, { error: { message: 'Unauthorized.' } });
      return;
    }
    if (!normalizedBaseUrl) {
      sendJson(res, 502, { error: { message: 'Free trial is unavailable.' } });
      return;
    }

    let body;
    try {
      body = await readJsonBody(req);
    } catch (error) {
      sendJson(res, error?.statusCode || 400, { error: { message: error?.message || 'Invalid request.' } });
      return;
    }

    const { messages, system } = extractTrialRequest(body);
    if (!messages.length) {
      sendJson(res, 400, { error: { message: 'Messages are required.' } });
      return;
    }

    // Internal plain-decision calls (auto-title / suggestions) should never burn a daily trial question.
    if (typeof system === 'string' && system.startsWith('Reply exactly as instructed')) {
      res.writeHead(200, {
        'Content-Type': 'text/event-stream; charset=utf-8',
        'Cache-Control': 'no-cache',
      });
      res.end('data: [DONE]\n\n');
      return;
    }

    const controller = new AbortController();
    const timer = setTimeout(() => controller.abort(), timeoutMs);
    const onClientClose = () => {
      if (!res.writableEnded) controller.abort();
    };
    res.on('close', onClientClose);

    try {
      const current = localState();
      const headers = {
        'Content-Type': 'application/json',
        'X-BioEZ': '1',
      };
      if (current.token) headers['X-Trial-Token'] = current.token;

      const upstream = await fetchImpl(`${normalizedBaseUrl}/complete`, {
        method: 'POST',
        headers,
        body: JSON.stringify({ messages, system }),
        signal: controller.signal,
      });

      if (!upstream.ok) {
        const data = await upstream.json().catch(() => ({}));
        if (typeof data?.left === 'number' || typeof data?.token === 'string' || typeof data?.day === 'string') {
          applyServerState({ left: data.left, day: data.day, token: data.token });
        } else if (upstream.status === 402) {
          applyServerState({ left: 0 });
        }
        const detail = typeof data?.detail === 'string' && data.detail
          ? data.detail
          : upstream.status === 402
            ? TRIAL_EXHAUSTED_MESSAGE
            : 'The free trial service is busy right now. Try again in a minute, or sign in and connect your own AI service.';
        lastError = detail;
        const proxyStatus = upstream.status === 402
          ? 402
          : upstream.status === 409
            ? 409
            : (upstream.status === 502 || upstream.status === 503)
              ? 502
              : 500;
        sendJson(res, proxyStatus, { error: { message: detail } });
        return;
      }

      if (!upstream.body) {
        sendJson(res, 502, { error: { message: 'The free trial service returned an empty stream.' } });
        return;
      }

      res.writeHead(200, {
        'Content-Type': 'text/event-stream; charset=utf-8',
        'Cache-Control': 'no-cache',
        Connection: 'keep-alive',
      });

      const reader = upstream.body.getReader();
      const decoder = new TextDecoder();
      let buffer = '';
      let sentDone = false;

      const processLine = line => {
        const trimmed = line.trim();
        if (!trimmed) return;
        let event;
        try {
          event = JSON.parse(trimmed);
        } catch {
          return;
        }
        if (typeof event.delta === 'string' && event.delta) {
          res.write(`data: ${JSON.stringify({ choices: [{ delta: { content: event.delta } }] })}\n\n`);
        } else if (event.done) {
          sessionStarted = true;
          applyServerState({ left: event.left, day: event.day, token: event.token });
          sentDone = true;
          res.write('data: [DONE]\n\n');
        } else if (event.error) {
          applyServerState({ left: event.left, day: event.day, token: event.token });
          const message = String(event.error);
          lastError = message;
          res.write(`data: ${JSON.stringify({ error: { message } })}\n\n`);
        }
      };

      for (;;) {
        const { done, value } = await reader.read();
        buffer += done ? decoder.decode() : decoder.decode(value, { stream: true });
        let newline;
        while ((newline = buffer.indexOf('\n')) !== -1) {
          const line = buffer.slice(0, newline);
          buffer = buffer.slice(newline + 1);
          processLine(line);
        }
        if (done) break;
      }
      if (buffer.trim()) processLine(buffer);
      if (!sentDone && !res.writableEnded) res.write('data: [DONE]\n\n');
      if (!res.writableEnded) res.end();
    } catch (error) {
      if (controller.signal.aborted && res.writableEnded) return;
      const message = error?.name === 'AbortError'
        ? 'The free trial request timed out. Try again or sign in with your own AI service.'
        : 'Could not reach the free trial service. Check your connection and try again.';
      lastError = message;
      if (!res.headersSent) {
        sendJson(res, 502, { error: { message } });
      } else if (!res.writableEnded) {
        res.write(`data: ${JSON.stringify({ error: { message } })}\n\n`);
        res.end();
      }
    } finally {
      clearTimeout(timer);
      res.off('close', onClientClose);
    }
  }

  function ensureServer() {
    if (server && serverPort) {
      return Promise.resolve({
        baseUrl: `http://127.0.0.1:${serverPort}/v1`,
        apiKey: shimToken,
        model: 'Free Trial',
      });
    }
    if (serverPromise) return serverPromise;
    serverPromise = new Promise((resolve, reject) => {
      const instance = http.createServer((req, res) => {
        void handleCompletion(req, res);
      });
      instance.once('error', error => {
        serverPromise = null;
        reject(error);
      });
      instance.listen(0, '127.0.0.1', () => {
        const address = instance.address();
        if (!address || typeof address === 'string') {
          try { instance.close(); } catch {}
          serverPromise = null;
          reject(new Error('Could not bind local trial proxy server.'));
          return;
        }
        server = instance;
        serverPort = address.port;
        resolve({
          baseUrl: `http://127.0.0.1:${serverPort}/v1`,
          apiKey: shimToken,
          model: 'Free Trial',
        });
      });
    });
    return serverPromise;
  }

  function dispose() {
    const active = server;
    server = null;
    serverPort = 0;
    serverPromise = null;
    if (!active) return;
    try { active.closeAllConnections?.(); } catch {}
    try { active.close(); } catch {}
  }

  return {
    uses,
    localState,
    left,
    started,
    markStarted,
    takeLastError,
    ensureServer,
    dispose,
  };
}

module.exports = {
  DEFAULT_TRIAL_URL,
  TRIAL_USES,
  TRIAL_EXHAUSTED_MESSAGE,
  resolveTrialUrl,
  isTrialShimConfig,
  extractTrialRequest,
  createTrialClient,
};
