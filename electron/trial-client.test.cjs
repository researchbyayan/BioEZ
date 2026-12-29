'use strict';

const test = require('node:test');
const assert = require('node:assert/strict');
const fs = require('node:fs');
const fsp = require('node:fs/promises');
const http = require('node:http');
const os = require('node:os');
const path = require('node:path');
const {
  DEFAULT_TRIAL_URL,
  TRIAL_USES,
  TRIAL_EXHAUSTED_MESSAGE,
  resolveTrialUrl,
  isTrialShimConfig,
  extractTrialRequest,
  createTrialClient,
} = require('./trial-client.cjs');

async function startFakeTrialServer(handler) {
  const server = http.createServer((req, res) => {
    const chunks = [];
    req.on('data', chunk => chunks.push(chunk));
    req.on('end', () => {
      const raw = Buffer.concat(chunks).toString('utf8');
      let body = null;
      try { body = raw ? JSON.parse(raw) : null; } catch {}
      void handler(req, res, body);
    });
  });
  await new Promise(resolve => server.listen(0, '127.0.0.1', resolve));
  const { port } = server.address();
  return {
    url: `http://127.0.0.1:${port}/bioez/api/trial`,
    close: () => new Promise(resolve => {
      server.closeAllConnections?.();
      server.close(() => resolve());
    }),
  };
}

test('resolveTrialUrl and isTrialShimConfig validate overrides and off switch', () => {
  assert.equal(resolveTrialUrl({}, false), DEFAULT_TRIAL_URL);
  assert.equal(resolveTrialUrl({ BIOEZ_TRIAL_URL: 'off' }, false), '');
  assert.equal(resolveTrialUrl({ BIOEZ_TRIAL_URL: 'OFF' }, true), '');
  assert.equal(resolveTrialUrl({ BIOEZ_TRIAL_URL: 'http://127.0.0.1:9999/bioez/api/trial/' }, false), 'http://127.0.0.1:9999/bioez/api/trial');
  assert.equal(resolveTrialUrl({ BIOEZ_TRIAL_URL: 'https://evil.example/trial' }, true), DEFAULT_TRIAL_URL);
  assert.equal(resolveTrialUrl({ BIOEZ_TRIAL_URL: 'http://insecure.example/trial' }, false), '');

  assert.equal(isTrialShimConfig({ provider: 'compatible', model: 'Free Trial', endpoint: 'http://127.0.0.1:54321/v1' }), true);
  assert.equal(isTrialShimConfig({ provider: 'compatible', model: 'gpt-4o', endpoint: 'http://127.0.0.1:54321/v1' }), false);
  assert.equal(isTrialShimConfig({ provider: 'compatible', model: 'Free Trial', endpoint: 'https://api.openai.com/v1' }), false);
});

test('localState resets daily usage automatically on UTC day rollover without network calls', async t => {
  const dir = await fsp.mkdtemp(path.join(os.tmpdir(), 'bioez-trial-rollover-'));
  t.after(() => fsp.rm(dir, { recursive: true, force: true }));
  const stateFile = path.join(dir, 'trial-state.json');

  let currentTime = Date.parse('2026-12-29T12:00:00Z');
  fs.writeFileSync(stateFile, JSON.stringify({ day: '2026-12-29', used: 5, token: 'tok-day1' }), 'utf8');

  const client = createTrialClient({ stateFile, now: () => currentTime });
  assert.equal(client.left(), 0);
  assert.equal(client.started(), true);
  assert.deepEqual(client.localState(), { day: '2026-12-29', used: 5, token: 'tok-day1' });

  // Advance to the next UTC calendar day: 5 fresh questions, preserving token for server identity.
  currentTime = Date.parse('2026-12-30T00:00:01Z');
  assert.equal(client.left(), TRIAL_USES);
  assert.equal(client.started(), false);
  assert.deepEqual(client.localState(), { day: '2026-12-30', used: 0, token: 'tok-day1' });
});

test('extractTrialRequest separates system prompt and preserves multimodal image_url payloads', () => {
  const imageUrl = 'data:image/png;base64,iVBORw0KGgo=';
  const extracted = extractTrialRequest({
    model: 'Free Trial',
    messages: [
      { role: 'system', content: 'You are BioEZ.' },
      {
        role: 'user',
        content: [
          { type: 'text', text: 'Identify this cell.' },
          { type: 'image_url', image_url: { url: imageUrl } },
        ],
      },
      { role: 'assistant', content: 'It is a plant cell.' },
    ],
  });
  assert.equal(extracted.system, 'You are BioEZ.');
  assert.equal(extracted.messages.length, 2);
  assert.deepEqual(extracted.messages[0], {
    role: 'user',
    content: [
      { type: 'text', text: 'Identify this cell.' },
      { type: 'image_url', image_url: { url: imageUrl } },
    ],
  });
  assert.deepEqual(extracted.messages[1], { role: 'assistant', content: 'It is a plant cell.' });
});

test('loopback OpenAI SSE proxy streams deltas, forwards images, persists state, handles errors and 402, and disposes cleanly', async t => {
  const dir = await fsp.mkdtemp(path.join(os.tmpdir(), 'bioez-trial-proxy-'));
  t.after(() => fsp.rm(dir, { recursive: true, force: true }));
  const stateFile = path.join(dir, 'trial-state.json');

  const received = [];
  let mode = 'ok';
  const fakeServer = await startFakeTrialServer((req, res, body) => {
    received.push({ url: req.url, headers: req.headers, body });
    if (req.headers['x-bioez'] !== '1') {
      res.writeHead(403, { 'Content-Type': 'application/json' });
      res.end(JSON.stringify({ detail: 'Missing header' }));
      return;
    }
    if (mode === '402') {
      res.writeHead(402, { 'Content-Type': 'application/json' });
      res.end(JSON.stringify({
        detail: TRIAL_EXHAUSTED_MESSAGE,
        left: 0,
        day: '2026-12-29',
        token: 'guest.5.2026-12-29.sig5',
      }));
      return;
    }
    if (mode === 'stream-error') {
      res.writeHead(200, { 'Content-Type': 'application/x-ndjson' });
      res.end(JSON.stringify({
        error: 'The free questions are busy right now.',
        left: 4,
        day: '2026-12-29',
        token: 'guest.1.2026-12-29.sig1',
      }) + '\n');
      return;
    }
    res.writeHead(200, { 'Content-Type': 'application/x-ndjson' });
    res.write(JSON.stringify({ delta: '{"blocks":[{"type":"markdown","text":"ATP ' }) + '\n');
    res.write(JSON.stringify({ delta: 'powers cells."}]}' }) + '\n');
    res.end(JSON.stringify({
      done: true,
      left: 4,
      day: '2026-12-29',
      token: 'guest.1.2026-12-29.sig1',
    }) + '\n');
  });
  t.after(() => fakeServer.close());

  const client = createTrialClient({
    stateFile,
    baseUrl: fakeServer.url,
    now: () => Date.parse('2026-12-29T15:00:00Z'),
  });
  t.after(() => client.dispose());

  const shim = await client.ensureServer();
  assert.match(shim.baseUrl, /^http:\/\/127\.0\.0\.1:\d+\/v1$/);
  assert.equal(shim.model, 'Free Trial');

  // Unauthenticated calls to the loopback shim are rejected.
  const unauth = await fetch(`${shim.baseUrl}/chat/completions`, {
    method: 'POST',
    headers: { 'Content-Type': 'application/json' },
    body: JSON.stringify({ messages: [{ role: 'user', content: 'hi' }] }),
  });
  assert.equal(unauth.status, 401);

  // Successful multimodal request streams OpenAI SSE and persists authoritative server state.
  const imageUrl = 'data:image/png;base64,AAAA';
  const okRes = await fetch(`${shim.baseUrl}/chat/completions`, {
    method: 'POST',
    headers: {
      'Content-Type': 'application/json',
      Authorization: `Bearer ${shim.apiKey}`,
    },
    body: JSON.stringify({
      model: 'Free Trial',
      stream: true,
      messages: [
        { role: 'system', content: 'BioEZ system prompt' },
        {
          role: 'user',
          content: [
            { type: 'text', text: 'Explain ATP' },
            { type: 'image_url', image_url: { url: imageUrl } },
          ],
        },
      ],
    }),
  });
  assert.equal(okRes.status, 200);
  const sseText = await okRes.text();
  const contentChunks = sseText
    .split('\n\n')
    .filter(frame => frame.startsWith('data: ') && frame !== 'data: [DONE]')
    .map(frame => JSON.parse(frame.slice(6)).choices[0].delta.content);
  assert.equal(contentChunks.join(''), '{"blocks":[{"type":"markdown","text":"ATP powers cells."}]}');
  assert.ok(sseText.includes('data: [DONE]'));

  assert.equal(received.length, 1);
  assert.equal(received[0].url, '/bioez/api/trial/complete');
  assert.equal(received[0].headers['x-bioez'], '1');
  assert.equal(received[0].body.system, 'BioEZ system prompt');
  assert.equal(received[0].body.messages[0].content[1].image_url.url, imageUrl);

  assert.equal(client.left(), 4);
  assert.equal(client.started(), true);
  const savedOnDisk = JSON.parse(fs.readFileSync(stateFile, 'utf8'));
  assert.deepEqual(savedOnDisk, { day: '2026-12-29', used: 1, token: 'guest.1.2026-12-29.sig1' });

  // Internal plain-decision calls (auto-title) short-circuit locally without hitting upstream.
  const titleRes = await fetch(`${shim.baseUrl}/chat/completions`, {
    method: 'POST',
    headers: { 'Content-Type': 'application/json', Authorization: `Bearer ${shim.apiKey}` },
    body: JSON.stringify({
      messages: [
        { role: 'system', content: 'Reply exactly as instructed, with nothing else.' },
        { role: 'user', content: 'Name this chat' },
      ],
    }),
  });
  assert.equal(titleRes.status, 200);
  assert.equal(received.length, 1);
  assert.equal(client.left(), 4);

  // Stream error passes error event cleanly and does not decrement left.
  mode = 'stream-error';
  const errRes = await fetch(`${shim.baseUrl}/chat/completions`, {
    method: 'POST',
    headers: { 'Content-Type': 'application/json', Authorization: `Bearer ${shim.apiKey}` },
    body: JSON.stringify({ messages: [{ role: 'user', content: 'Explain mitosis' }] }),
  });
  assert.equal(errRes.status, 200);
  const errBody = await errRes.text();
  assert.ok(errBody.includes('The free questions are busy right now.'));
  assert.equal(received[1].headers['x-trial-token'], 'guest.1.2026-12-29.sig1');
  assert.equal(client.left(), 4);

  // HTTP 402 exhaustion returns 402 JSON and updates local left to 0.
  mode = '402';
  const exhaustedRes = await fetch(`${shim.baseUrl}/chat/completions`, {
    method: 'POST',
    headers: { 'Content-Type': 'application/json', Authorization: `Bearer ${shim.apiKey}` },
    body: JSON.stringify({ messages: [{ role: 'user', content: 'One more' }] }),
  });
  assert.equal(exhaustedRes.status, 402);
  const exhaustedJson = await exhaustedRes.json();
  assert.equal(exhaustedJson.error.message, TRIAL_EXHAUSTED_MESSAGE);
  assert.equal(client.left(), 0);
  assert.equal(client.takeLastError(), TRIAL_EXHAUSTED_MESSAGE);

  // dispose() closes the loopback server cleanly.
  client.dispose();
  await assert.rejects(() => fetch(`${shim.baseUrl}/chat/completions`, {
    method: 'POST',
    headers: { 'Content-Type': 'application/json', Authorization: `Bearer ${shim.apiKey}` },
    body: JSON.stringify({ messages: [{ role: 'user', content: 'after dispose' }] }),
  }));
});
