'use strict';

const test = require('node:test');
const assert = require('node:assert/strict');
const fs = require('node:fs');
const fsp = require('node:fs/promises');
const os = require('node:os');
const path = require('node:path');
const { createHash } = require('node:crypto');
const { execFileSync } = require('node:child_process');

const { systemTar } = require('./hf-assets.cjs');
const { MODEL_NAME, MAX_WAV_BYTES, createDictation } = require('./whisper.cjs');

const VALID_REV = 'd'.repeat(40);
// The stand-in whisper programs are #! scripts, which Windows cannot start directly.
const CAN_RUN_SCRIPTS = process.platform !== 'win32';

function sha256Hex(buf) {
  return createHash('sha256').update(buf).digest('hex');
}

function makeValidWav(payloadSize = 64) {
  const buf = Buffer.alloc(44 + payloadSize, 0);
  buf.write('RIFF', 0, 4, 'ascii');
  buf.writeUInt32LE(36 + payloadSize, 4);
  buf.write('WAVE', 8, 4, 'ascii');
  buf.write('fmt ', 12, 4, 'ascii');
  buf.writeUInt32LE(16, 16);
  buf.writeUInt16LE(1, 20);
  buf.writeUInt16LE(1, 22);
  buf.writeUInt32LE(16000, 24);
  buf.writeUInt32LE(32000, 28);
  buf.writeUInt16LE(2, 32);
  buf.writeUInt16LE(16, 34);
  buf.write('data', 36, 4, 'ascii');
  buf.writeUInt32LE(payloadSize, 40);
  return buf;
}

async function createDictationPack(workDir, scriptBody) {
  const srcDir = path.join(workDir, 'pack-src');
  await fsp.mkdir(srcDir, { recursive: true });
  const binPath = path.join(srcDir, 'whisper-cli');
  await fsp.writeFile(binPath, scriptBody, { mode: 0o755 });
  await fsp.writeFile(path.join(srcDir, MODEL_NAME), Buffer.from('fake-ggml-model'));
  const tgzPath = path.join(workDir, 'dictation.tar.gz');
  execFileSync(systemTar(), ['-czf', tgzPath, '-C', srcDir, 'whisper-cli', MODEL_NAME]);
  const tgzBuf = await fsp.readFile(tgzPath);
  const sha = sha256Hex(tgzBuf);
  const manifestPath = path.join(workDir, 'manifest.json');
  await fsp.writeFile(manifestPath, JSON.stringify({
    schemaVersion: 1,
    repo: 'bioez/assets',
    revision: VALID_REV,
    models: {},
    dictation: {
      'mac-arm64': {
        path: 'dictation/mac-arm64.tar.gz',
        size: tgzBuf.length,
        unpacked: 8192,
        sha256: sha,
      },
      'mac-x64': null,
      'windows-x64': null,
      'linux-x64': null,
    },
    tools: {},
  }));
  return { tgzBuf, sha, manifestPath };
}

test('createDictation reports ready for installed local copy, missing when downloadable, and unavailable on unsupported platform', async t => {
  const workDir = await fsp.mkdtemp(path.join(os.tmpdir(), 'bioez-whisper-status-'));
  t.after(() => fsp.rm(workDir, { recursive: true, force: true }));

  const { tgzBuf, manifestPath } = await createDictationPack(workDir, '#!/bin/sh\necho hi\n');

  // Local copy installed
  const localDict = createDictation({
    userDataDir: path.join(workDir, 'u1'),
    manifestPath,
    platform: 'darwin',
    arch: 'arm64',
    findOwn: () => ({ binary: '/fake/whisper-cli', model: `/fake/${MODEL_NAME}` }),
  });
  assert.deepEqual(localDict.status(), { available: true, state: 'ready', model: MODEL_NAME });
  assert.deepEqual(await localDict.download(), { available: true, state: 'ready', model: MODEL_NAME });

  // Downloadable on supported platform when not yet installed
  const downloadable = createDictation({
    userDataDir: path.join(workDir, 'u2'),
    manifestPath,
    platform: 'darwin',
    arch: 'arm64',
    findOwn: () => null,
  });
  assert.deepEqual(downloadable.status(), {
    available: true,
    state: 'missing',
    total: tgzBuf.length,
    model: MODEL_NAME,
  });

  // Unsupported platform
  const unsupported = createDictation({
    userDataDir: path.join(workDir, 'u3'),
    manifestPath,
    platform: 'freebsd',
    arch: 'x64',
    findOwn: () => null,
  });
  assert.deepEqual(unsupported.status(), { available: false, state: 'unavailable', model: null });

  // Target with null entry in manifest
  const unconfiguredTarget = createDictation({
    userDataDir: path.join(workDir, 'u4'),
    manifestPath,
    platform: 'linux',
    arch: 'x64',
    findOwn: () => null,
  });
  assert.deepEqual(unconfiguredTarget.status(), { available: false, state: 'unavailable', model: null });
});

test('createDictation supports download progress, cancel mid-download, error recovery, and retry to ready', async t => {
  const workDir = await fsp.mkdtemp(path.join(os.tmpdir(), 'bioez-whisper-dl-'));
  t.after(() => fsp.rm(workDir, { recursive: true, force: true }));

  const { tgzBuf, manifestPath } = await createDictationPack(workDir, '#!/bin/sh\necho ready\n');
  const userDataDir = path.join(workDir, 'user-data');
  const events = [];

  let mode = 'hang-after-first-chunk';
  let seenRangeOnRetry = null;

  const fetchImpl = async (_url, init = {}) => {
    if (mode === 'offline') {
      throw new TypeError('offline');
    }
    const range = init.headers?.Range;
    if (mode === 'hang-after-first-chunk') {
      const split = Math.max(1, Math.floor(tgzBuf.length / 2));
      return new Response(
        new ReadableStream({
          start(controller) {
            controller.enqueue(tgzBuf.subarray(0, split));
            init.signal?.addEventListener('abort', () => controller.error(new Error('aborted')), { once: true });
          },
        }),
        { status: 200, headers: { 'content-length': String(tgzBuf.length) } }
      );
    }
    if (range) {
      seenRangeOnRetry = range;
      const start = Number(/^bytes=(\d+)-$/.exec(range)[1]);
      const rest = tgzBuf.subarray(start);
      return new Response(rest, {
        status: 206,
        headers: {
          'content-range': `bytes ${start}-${tgzBuf.length - 1}/${tgzBuf.length}`,
          'content-length': String(rest.length),
        },
      });
    }
    return new Response(tgzBuf, { status: 200, headers: { 'content-length': String(tgzBuf.length) } });
  };

  let cancelResult = null;
  let dictation;
  dictation = createDictation({
    userDataDir,
    manifestPath,
    platform: 'darwin',
    arch: 'arm64',
    findOwn: () => null,
    fetchImpl,
    sendStatus: s => {
      events.push(s);
      if (mode === 'hang-after-first-chunk' && s.state === 'downloading' && s.received > 0 && !cancelResult) {
        cancelResult = dictation.cancel();
      }
    },
    options: { retryDelays: [], tar: systemTar() },
  });

  // 1. Start download, wait for first chunk to be written, then cancel deterministically.
  const afterCancel = await dictation.download();
  assert.equal(cancelResult.state, 'missing');
  assert.equal(cancelResult.available, true);
  assert.equal(afterCancel.state, 'missing');
  assert.equal(afterCancel.available, true);

  // 2. Simulate offline failure -> state becomes error.
  mode = 'offline';
  const afterError = await dictation.download();
  assert.equal(afterError.state, 'error');
  assert.equal(afterError.available, true);
  assert.ok(typeof afterError.message === 'string' && afterError.message.length > 0);

  // 3. Retry -> resumes from .part and finishes in ready state.
  mode = 'complete';
  const afterRetry = await dictation.download();
  assert.deepEqual(afterRetry, { available: true, state: 'ready', model: MODEL_NAME });
  assert.ok(seenRangeOnRetry && seenRangeOnRetry.startsWith('bytes='), 'retry should resume from partial .part');
  assert.ok(events.some(e => e.state === 'downloading'));
  assert.ok(events.some(e => e.state === 'ready'));
});

test('createDictation transcribes WAV via stdin without temp files, and handles crash and timeout', { skip: !CAN_RUN_SCRIPTS }, async t => {
  const workDir = await fsp.mkdtemp(path.join(os.tmpdir(), 'bioez-whisper-run-'));
  t.after(() => fsp.rm(workDir, { recursive: true, force: true }));

  const modelFile = path.join(workDir, MODEL_NAME);
  await fsp.writeFile(modelFile, Buffer.from('fake-model'));

  // Fake whisper-cli script that verifies args + stdin WAV header and prints transcript.
  const okBin = path.join(workDir, 'whisper-ok');
  await fsp.writeFile(
    okBin,
    `#!${process.execPath}\n` +
    `const fs = require('node:fs');\n` +
    `const args = process.argv.slice(2);\n` +
    `const expected = ['-m', '${MODEL_NAME}', '-f', '-', '-of', 'text', '-nt', '-np', '-l', 'en'];\n` +
    `if (JSON.stringify(args) !== JSON.stringify(expected)) {\n` +
    `  process.stderr.write('bad args: ' + JSON.stringify(args));\n` +
    `  process.exit(2);\n` +
    `}\n` +
    `const chunks = [];\n` +
    `process.stdin.on('data', c => chunks.push(c));\n` +
    `process.stdin.on('end', () => {\n` +
    `  const buf = Buffer.concat(chunks);\n` +
    `  if (buf.toString('ascii', 0, 4) !== 'RIFF' || buf.toString('ascii', 8, 12) !== 'WAVE') {\n` +
    `    process.stderr.write('bad stdin wav');\n` +
    `    process.exit(3);\n` +
    `  }\n` +
    `  process.stdout.write('[BLANK_AUDIO]\\n  ATP synthase makes ATP  \\n');\n` +
    `});\n`,
    { mode: 0o755 }
  );

  const okDict = createDictation({
    userDataDir: workDir,
    findOwn: () => ({ binary: okBin, model: modelFile }),
  });
  const wavB64 = makeValidWav(128).toString('base64');
  assert.equal(await okDict.transcribe(wavB64), 'ATP synthase makes ATP');

  // Crash (non-zero exit)
  const crashBin = path.join(workDir, 'whisper-crash');
  await fsp.writeFile(
    crashBin,
    `#!${process.execPath}\nprocess.stderr.write('simulated crash');\nprocess.exit(1);\n`,
    { mode: 0o755 }
  );
  const crashDict = createDictation({
    userDataDir: workDir,
    findOwn: () => ({ binary: crashBin, model: modelFile }),
  });
  await assert.rejects(() => crashDict.transcribe(wavB64), /simulated crash/);

  // Timeout
  const slowBin = path.join(workDir, 'whisper-slow');
  await fsp.writeFile(
    slowBin,
    `#!${process.execPath}\nsetTimeout(() => {}, 10000);\n`,
    { mode: 0o755 }
  );
  const slowDict = createDictation({
    userDataDir: workDir,
    findOwn: () => ({ binary: slowBin, model: modelFile }),
    timeoutMs: 80,
  });
  await assert.rejects(() => slowDict.transcribe(wavB64), /timed out/i);

});

test('createDictation rejects invalid, empty, short and oversized WAV without starting whisper-cli', async t => {
  const workDir = await fsp.mkdtemp(path.join(os.tmpdir(), 'bioez-whisper-invalid-'));
  t.after(() => fsp.rm(workDir, { recursive: true, force: true }));

  // Invalid WAV header, empty, short, and over-limit (>12 MB) reject without spawning.
  let spawnAvoided = true;
  const guardDict = createDictation({
    userDataDir: workDir,
    findOwn: () => {
      spawnAvoided = false;
      return { binary: 'unused', model: 'unused' };
    },
  });
  await assert.rejects(() => guardDict.transcribe(''), /No audio recorded/);
  await assert.rejects(() => guardDict.transcribe(Buffer.alloc(20).toString('base64')), /empty or too long/);
  await assert.rejects(() => guardDict.transcribe(Buffer.alloc(64, 0x41).toString('base64')), /Invalid audio format/);
  const overLimitB64 = Buffer.alloc(MAX_WAV_BYTES + 100, 0).toString('base64');
  await assert.rejects(() => guardDict.transcribe(overLimitB64), /empty or too long/);
  assert.equal(spawnAvoided, true, 'invalid or oversized WAV must fail before locating binary');
});

test('createDictation downloads, verifies, unpacks, and runs whisper-cli against a real local HTTP stand-in server', async t => {
  const http = require('node:http');
  const workDir = await fsp.mkdtemp(path.join(os.tmpdir(), 'bioez-whisper-http-'));
  t.after(() => fsp.rm(workDir, { recursive: true, force: true }));

  const scriptBody =
    `#!${process.execPath}\n` +
    `process.stdin.resume();\n` +
    `process.stdin.on('end', () => process.stdout.write('Mitosis divides the nucleus\\n'));\n`;
  const { tgzBuf, sha, manifestPath } = await createDictationPack(workDir, scriptBody);

  const expectedPath = `/bioez/assets/resolve/${VALID_REV}/dictation/mac-arm64.tar.gz`;
  let hits = 0;
  const server = http.createServer((req, res) => {
    if (req.url !== expectedPath) {
      res.writeHead(404);
      res.end();
      return;
    }
    hits++;
    const range = req.headers.range;
    if (range) {
      const start = Number(/^bytes=(\d+)-$/.exec(range)?.[1] || 0);
      const slice = tgzBuf.subarray(start);
      res.writeHead(206, {
        'Content-Range': `bytes ${start}-${tgzBuf.length - 1}/${tgzBuf.length}`,
        'Content-Length': String(slice.length),
      });
      res.end(slice);
      return;
    }
    res.writeHead(200, { 'Content-Length': String(tgzBuf.length) });
    res.end(tgzBuf);
  });
  await new Promise(resolve => server.listen(0, '127.0.0.1', resolve));
  t.after(() => new Promise(resolve => server.close(resolve)));
  const base = `http://127.0.0.1:${server.address().port}`;

  const userDataDir = path.join(workDir, 'user-data');
  // Seed a partial download so Range resume runs over real HTTP.
  const dictDir = path.join(userDataDir, 'hf-assets', 'dictation');
  await fsp.mkdir(dictDir, { recursive: true });
  await fsp.writeFile(path.join(dictDir, `${sha}.part`), tgzBuf.subarray(0, Math.floor(tgzBuf.length / 2)));

  const dict = createDictation({
    userDataDir,
    manifestPath,
    platform: 'darwin',
    arch: 'arm64',
    findOwn: () => null,
    fetchImpl: (url, init) => fetch(String(url).replace('https://huggingface.co', base), init),
    options: { retryDelays: [], tar: systemTar() },
  });

  const result = await dict.download();
  assert.equal(result.state, 'ready');
  assert.equal(hits, 1);
  if (!CAN_RUN_SCRIPTS) return;
  const text = await dict.transcribe(makeValidWav(96).toString('base64'));
  assert.equal(text, 'Mitosis divides the nucleus');
});
