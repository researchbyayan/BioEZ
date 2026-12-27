'use strict';

const test = require('node:test');
const assert = require('node:assert/strict');
const fs = require('node:fs');
const fsp = require('node:fs/promises');
const os = require('node:os');
const path = require('node:path');
const zlib = require('node:zlib');
const { createHash } = require('node:crypto');
const { execFileSync } = require('node:child_process');

const {
  MARKER,
  TARGETS,
  AssetError,
  currentTarget,
  parseManifest,
  loadManifest,
  resolveEntry,
  isAllowedHfUrl,
  systemTar,
  downloadVerifiedFile,
  downloadVerifiedArchive,
  createModelLoader,
} = require('./hf-assets.cjs');

const VALID_REV = 'a'.repeat(40);
const OTHER_REV = 'b'.repeat(40);

function sha256Hex(buf) {
  return createHash('sha256').update(buf).digest('hex');
}

function makeStream(chunks, { delayMs = 0, onChunk } = {}) {
  return new ReadableStream({
    async start(controller) {
      try {
        for (let i = 0; i < chunks.length; i++) {
          if (delayMs > 0) await new Promise(r => setTimeout(r, delayMs));
          if (onChunk) await onChunk(i);
          controller.enqueue(chunks[i]);
        }
        controller.close();
      } catch (err) {
        controller.error(err);
      }
    },
  });
}

function makeRangeFetch(payload, { headersExtra = {}, chunkSize = 1024, delayMs = 0, onRequest } = {}) {
  return async (url, init = {}) => {
    const reqHeaders = init.headers || {};
    if (onRequest) await onRequest(url, init);
    const range = reqHeaders.Range || reqHeaders.range;
    if (range) {
      const m = /^bytes=(\d+)-$/.exec(range);
      const start = m ? Number(m[1]) : 0;
      if (start >= payload.length) {
        return new Response(null, { status: 416, headers: { 'content-range': `bytes */${payload.length}` } });
      }
      const slice = payload.subarray(start);
      const chunks = [];
      for (let i = 0; i < slice.length; i += chunkSize) {
        chunks.push(slice.subarray(i, i + chunkSize));
      }
      return new Response(makeStream(chunks, { delayMs }), {
        status: 206,
        headers: {
          'content-range': `bytes ${start}-${payload.length - 1}/${payload.length}`,
          'content-length': String(slice.length),
          ...headersExtra,
        },
      });
    }
    const chunks = [];
    for (let i = 0; i < payload.length; i += chunkSize) {
      chunks.push(payload.subarray(i, i + chunkSize));
    }
    return new Response(makeStream(chunks, { delayMs }), {
      status: 200,
      headers: {
        'content-length': String(payload.length),
        ...headersExtra,
      },
    });
  };
}

// Create a minimal USTAR tar archive containing one entry (even a malicious path like "../escape.txt")
// and gzip-compress it so we can test tar path-traversal rejection deterministically.
function buildRawTarGz(entryName, contentBuf) {
  const header = Buffer.alloc(512, 0);
  header.write(entryName, 0, Math.min(entryName.length, 100), 'utf8');
  header.write('0000644\0', 100, 8, 'ascii');
  header.write('0000000\0', 108, 8, 'ascii');
  header.write('0000000\0', 116, 8, 'ascii');
  header.write(contentBuf.length.toString(8).padStart(11, '0') + '\0', 124, 12, 'ascii');
  header.write(Math.floor(Date.now() / 1000).toString(8).padStart(11, '0') + '\0', 136, 12, 'ascii');
  header.fill(0x20, 148, 156); // checksum placeholder spaces
  header.write('0', 156, 1, 'ascii'); // regular file
  header.write('ustar\0', 257, 6, 'ascii');
  header.write('00', 263, 2, 'ascii');
  let sum = 0;
  for (let i = 0; i < 512; i++) sum += header[i];
  header.write(sum.toString(8).padStart(6, '0') + '\0 ', 148, 8, 'ascii');

  const padLen = (512 - (contentBuf.length % 512)) % 512;
  const tarBuf = Buffer.concat([header, contentBuf, Buffer.alloc(padLen, 0), Buffer.alloc(1024, 0)]);
  return zlib.gzipSync(tarBuf);
}

test('shared/hf-assets-manifest.json is valid and matches all 33 repo GLB files', () => {
  const repoRoot = path.join(__dirname, '..');
  const manifestPath = path.join(repoRoot, 'shared', 'hf-assets-manifest.json');
  const modelsDir = path.join(repoRoot, 'frontend', 'src', 'diagrams', 'models');

  const manifest = loadManifest(manifestPath);
  assert.ok(manifest, 'manifest should parse cleanly');
  assert.equal(manifest.schemaVersion, 1);

  const ids = Object.keys(manifest.models);
  assert.equal(ids.length, 33);
  assert.deepEqual(ids, [...ids].sort(), 'model keys must be sorted');

  for (const id of ids) {
    const entry = manifest.models[id];
    const glbPath = path.join(modelsDir, `${id}.glb`);
    const buf = fs.readFileSync(glbPath);
    assert.equal(entry.path, `models/${id}.glb`);
    assert.equal(entry.size, buf.length);
    assert.equal(entry.sha256, sha256Hex(buf));
  }

  // Uploaded models resolve to a link pinned to one exact Hugging Face version.
  for (const id of ids) {
    assert.equal(
      resolveEntry(manifest, 'model', id)?.url,
      `https://huggingface.co/${manifest.repo}/resolve/${manifest.revision}/models/${id}.glb`,
    );
  }
  assert.deepEqual(Object.keys(manifest.dictation), ['mac-arm64', 'mac-x64', 'windows-x64']);
  for (const target of ['mac-arm64', 'mac-x64', 'windows-x64']) {
    const { sha256, url } = resolveEntry(manifest, 'dictation', target);
    assert.equal(
      url,
      `https://huggingface.co/${manifest.repo}/resolve/${manifest.revision}/dictation/${target}/${sha256}.tar.gz`,
    );
  }
  // primer3 has not been uploaded yet.
  assert.equal(resolveEntry(manifest, 'primer3', 'mac-arm64'), null);
});

test('manifest parsing and resolveEntry enforce strict schema, repo, revision, path, size, and hash rules', () => {
  const hash = sha256Hex(Buffer.from('hello'));
  const valid = parseManifest(JSON.stringify({
    schemaVersion: 1,
    repo: 'bioez/assets-v1',
    revision: VALID_REV,
    models: {
      'animal-cell': { path: 'models/animal-cell.glb', size: 123, sha256: hash },
      'custom-rev': { path: 'models/custom.glb', size: 45, sha256: hash, revision: OTHER_REV },
      'bad-rev': { path: 'models/bad.glb', size: 45, sha256: hash, revision: 'main' },
      'bad-path-dotdot': { path: '../secret.glb', size: 45, sha256: hash },
      'bad-path-abs': { path: '/etc/passwd', size: 45, sha256: hash },
      'bad-path-space': { path: 'models/my cell.glb', size: 45, sha256: hash },
      'bad-hash': { path: 'models/x.glb', size: 45, sha256: hash.toUpperCase() },
      'bad-size': { path: 'models/x.glb', size: 0, sha256: hash },
    },
    dictation: {
      'mac-arm64': { path: 'dictation/mac-arm64.tar.gz', size: 1000, unpacked: 5000, sha256: hash },
      'linux-x64': { path: 'dictation/linux-x64.tar.gz', size: 1000, sha256: hash },
    },
    tools: {
      primer3: {
        'mac-arm64': { path: 'tools/primer3-mac-arm64.tar.gz', size: 500, unpacked: 2000, sha256: hash },
      },
    },
  }));
  assert.ok(valid);

  const modelEntry = resolveEntry(valid, 'model', 'animal-cell');
  assert.equal(modelEntry.url, `https://huggingface.co/bioez/assets-v1/resolve/${VALID_REV}/models/animal-cell.glb`);
  assert.equal(modelEntry.size, 123);

  const customRevEntry = resolveEntry(valid, 'model', 'custom-rev');
  assert.equal(customRevEntry.url, `https://huggingface.co/bioez/assets-v1/resolve/${OTHER_REV}/models/custom.glb`);

  assert.equal(resolveEntry(valid, 'model', 'bad-rev'), null);
  assert.equal(resolveEntry(valid, 'model', 'bad-path-dotdot'), null);
  assert.equal(resolveEntry(valid, 'model', 'bad-path-abs'), null);
  assert.equal(resolveEntry(valid, 'model', 'bad-path-space'), null);
  assert.equal(resolveEntry(valid, 'model', 'bad-hash'), null);
  assert.equal(resolveEntry(valid, 'model', 'bad-size'), null);

  const dictEntry = resolveEntry(valid, 'dictation', 'mac-arm64');
  assert.equal(dictEntry.unpacked, 5000);
  assert.equal(resolveEntry(valid, 'dictation', 'linux-x64'), null); // missing unpacked

  const primerEntry = resolveEntry(valid, 'primer3', 'mac-arm64');
  assert.equal(primerEntry.url, `https://huggingface.co/bioez/assets-v1/resolve/${VALID_REV}/tools/primer3-mac-arm64.tar.gz`);

  // Bad top-level manifests
  assert.equal(parseManifest('not-json'), null);
  assert.equal(parseManifest({ schemaVersion: 2 }), null);
  assert.equal(parseManifest({ schemaVersion: 1, repo: 'noslash' }), null);
  assert.equal(parseManifest({ schemaVersion: 1, repo: '../evil' }), null);
  assert.equal(parseManifest({ schemaVersion: 1, repo: 'a/b', revision: 'main' }), null);
  assert.equal(parseManifest({ schemaVersion: 1, repo: 'a/b', revision: 'A'.repeat(40) }), null);
});

test('currentTarget maps supported platforms and returns null for unsupported platforms', () => {
  assert.equal(Object.keys(TARGETS).length, 4);
  assert.equal(currentTarget('darwin', 'arm64'), 'mac-arm64');
  assert.equal(currentTarget('darwin', 'x64'), 'mac-x64');
  assert.equal(currentTarget('win32', 'x64'), 'windows-x64');
  assert.equal(currentTarget('linux', 'x64'), 'linux-x64');
  assert.equal(currentTarget('freebsd', 'x64'), null);
  assert.equal(currentTarget('win32', 'arm64'), null);
  assert.equal(currentTarget('linux', 'arm64'), null);
});

test('isAllowedHfUrl enforces HTTPS-only, HF-host-only, no credentials, and test-only loopback', () => {
  assert.equal(isAllowedHfUrl('https://huggingface.co/org/repo/resolve/abc/file.glb'), true);
  assert.equal(isAllowedHfUrl('https://cdn-lfs.hf.co/repos/123/blob'), true);
  assert.equal(isAllowedHfUrl('https://cas-bridge.xethub.hf.co/xet-bridge-us/123'), true);
  assert.equal(isAllowedHfUrl('https://hf.co/org/repo/resolve/abc/file.glb'), true);
  assert.equal(isAllowedHfUrl('https://cdn-lfs-us-1.huggingface.co/blob'), true);

  assert.equal(isAllowedHfUrl('http://huggingface.co/org/repo/file.glb'), false);
  assert.equal(isAllowedHfUrl('https://user:pass@huggingface.co/org/repo/file.glb'), false);
  assert.equal(isAllowedHfUrl('https://evil.example/file.glb'), false);
  assert.equal(isAllowedHfUrl('https://huggingface.co.evil.example/file.glb'), false);
  assert.equal(isAllowedHfUrl('https://not-hf.co/file.glb'), false);
  assert.equal(isAllowedHfUrl('file:///etc/passwd'), false);
  assert.equal(isAllowedHfUrl('http://127.0.0.1:8080/file.glb'), false);

  assert.equal(isAllowedHfUrl('http://127.0.0.1:8080/file.glb', { allowHttpLoopback: true }), true);
  assert.equal(isAllowedHfUrl('http://localhost:8080/file.glb', { allowHttpLoopback: true }), true);
  assert.equal(isAllowedHfUrl('http://user:pass@127.0.0.1:8080/file.glb', { allowHttpLoopback: true }), false);
  assert.equal(isAllowedHfUrl('http://huggingface.co/file.glb', { allowHttpLoopback: true }), false);
  assert.equal(isAllowedHfUrl('http://evil.example/file.glb', { allowHttpLoopback: true }), false);
});

test('downloadVerifiedFile follows allowed HF redirects, never sends Authorization, and rejects non-HF redirects', async t => {
  const dir = await fsp.mkdtemp(path.join(os.tmpdir(), 'bioez-hf-redir-'));
  t.after(() => fsp.rm(dir, { recursive: true, force: true }));

  const payload = Buffer.from('glb-binary-payload-content');
  const sha = sha256Hex(payload);
  const seenUrls = [];
  const seenAuth = [];

  const fetchGood = async (url, init) => {
    seenUrls.push(url);
    seenAuth.push(init.headers?.Authorization || init.headers?.authorization || null);
    if (url.startsWith('https://huggingface.co/')) {
      return new Response(null, { status: 302, headers: { location: 'https://cdn-lfs.hf.co/step1' } });
    }
    if (url === 'https://cdn-lfs.hf.co/step1') {
      return new Response(null, { status: 307, headers: { location: 'https://cas-bridge.xethub.hf.co/final' } });
    }
    return new Response(payload, { status: 200, headers: { 'content-length': String(payload.length) } });
  };

  const outPath = await downloadVerifiedFile({
    url: `https://huggingface.co/org/repo/resolve/${VALID_REV}/models/test.glb`,
    size: payload.length,
    sha256: sha,
    destDir: dir,
    fileName: 'test.glb',
    fetchImpl: fetchGood,
    options: { retryDelays: [] },
  });

  assert.equal(outPath, path.join(dir, 'test.glb'));
  assert.deepEqual(await fsp.readFile(outPath), payload);
  assert.equal(fs.existsSync(path.join(dir, `${sha}.part`)), false);
  assert.deepEqual(seenUrls, [
    `https://huggingface.co/org/repo/resolve/${VALID_REV}/models/test.glb`,
    'https://cdn-lfs.hf.co/step1',
    'https://cas-bridge.xethub.hf.co/final',
  ]);
  assert.deepEqual(seenAuth, [null, null, null]);

  // Cache reuse: second call returns immediately without calling fetch.
  let calledAgain = false;
  const cachedPath = await downloadVerifiedFile({
    url: `https://huggingface.co/org/repo/resolve/${VALID_REV}/models/test.glb`,
    size: payload.length,
    sha256: sha,
    destDir: dir,
    fileName: 'test.glb',
    fetchImpl: async () => { calledAgain = true; throw new Error('should not fetch'); },
  });
  assert.equal(cachedPath, outPath);
  assert.equal(calledAgain, false);

  // Redirect to disallowed host is rejected with insecure.
  const dirBad = await fsp.mkdtemp(path.join(os.tmpdir(), 'bioez-hf-badredir-'));
  t.after(() => fsp.rm(dirBad, { recursive: true, force: true }));
  await assert.rejects(
    () => downloadVerifiedFile({
      url: `https://huggingface.co/org/repo/resolve/${VALID_REV}/models/test.glb`,
      size: payload.length,
      sha256: sha,
      destDir: dirBad,
      fileName: 'test.glb',
      fetchImpl: async () => new Response(null, { status: 302, headers: { location: 'https://evil.example/pwn.glb' } }),
      options: { retryDelays: [] },
    }),
    err => err instanceof AssetError && err.code === 'insecure'
  );
});

test('downloadVerifiedFile deletes .part and never returns file on wrong hash or wrong size', async t => {
  const dir = await fsp.mkdtemp(path.join(os.tmpdir(), 'bioez-hf-bad-'));
  t.after(() => fsp.rm(dir, { recursive: true, force: true }));

  const goodPayload = Buffer.from('expected-bytes-12345');
  const badPayload = Buffer.from('corrupted-byte-99999');
  assert.equal(goodPayload.length, badPayload.length);
  const expectedSha = sha256Hex(goodPayload);

  // Wrong hash
  await assert.rejects(
    () => downloadVerifiedFile({
      url: `https://huggingface.co/org/repo/resolve/${VALID_REV}/models/a.glb`,
      size: goodPayload.length,
      sha256: expectedSha,
      destDir: dir,
      fileName: 'a.glb',
      fetchImpl: async () => new Response(badPayload, { status: 200, headers: { 'content-length': String(badPayload.length) } }),
      options: { retryDelays: [] },
    }),
    err => err instanceof AssetError && err.code === 'damaged'
  );
  assert.equal(fs.existsSync(path.join(dir, `${expectedSha}.part`)), false);
  assert.equal(fs.existsSync(path.join(dir, 'a.glb')), false);

  // Wrong Content-Length size
  await assert.rejects(
    () => downloadVerifiedFile({
      url: `https://huggingface.co/org/repo/resolve/${VALID_REV}/models/b.glb`,
      size: goodPayload.length,
      sha256: expectedSha,
      destDir: dir,
      fileName: 'b.glb',
      fetchImpl: async () => new Response(Buffer.from('short'), { status: 200, headers: { 'content-length': '5' } }),
      options: { retryDelays: [] },
    }),
    err => err instanceof AssetError && err.code === 'damaged'
  );
  assert.equal(fs.existsSync(path.join(dir, `${expectedSha}.part`)), false);
  assert.equal(fs.existsSync(path.join(dir, 'b.glb')), false);

  // Stream exceeds expected size without Content-Length
  await assert.rejects(
    () => downloadVerifiedFile({
      url: `https://huggingface.co/org/repo/resolve/${VALID_REV}/models/c.glb`,
      size: goodPayload.length,
      sha256: expectedSha,
      destDir: dir,
      fileName: 'c.glb',
      fetchImpl: async () => new Response(makeStream([Buffer.concat([goodPayload, Buffer.from('extra')])]), { status: 200 }),
      options: { retryDelays: [] },
    }),
    err => err instanceof AssetError && err.code === 'damaged'
  );
  assert.equal(fs.existsSync(path.join(dir, `${expectedSha}.part`)), false);
  assert.equal(fs.existsSync(path.join(dir, 'c.glb')), false);
});

test('downloadVerifiedFile handles offline error, low disk space, mid-download cancel, and Range resume (206 + 416)', async t => {
  const dir = await fsp.mkdtemp(path.join(os.tmpdir(), 'bioez-hf-res-'));
  t.after(() => fsp.rm(dir, { recursive: true, force: true }));

  const payload = Buffer.alloc(8192, 0x42);
  const sha = sha256Hex(payload);
  const url = `https://huggingface.co/org/repo/resolve/${VALID_REV}/models/r.glb`;

  // Offline
  await assert.rejects(
    () => downloadVerifiedFile({
      url,
      size: payload.length,
      sha256: sha,
      destDir: dir,
      fileName: 'r.glb',
      fetchImpl: async () => { throw new TypeError('fetch failed'); },
      options: { retryDelays: [] },
    }),
    err => err instanceof AssetError && err.code === 'offline'
  );

  // Low disk space
  await assert.rejects(
    () => downloadVerifiedFile({
      url,
      size: payload.length,
      sha256: sha,
      destDir: dir,
      fileName: 'r.glb',
      fetchImpl: makeRangeFetch(payload),
      options: { retryDelays: [], freeSpace: async () => 1024 },
    }),
    err => err instanceof AssetError && err.code === 'disk'
  );

  // Cancel mid-download leaves partial .part for clean resume
  const controller = new AbortController();
  const seenProgress = [];
  await assert.rejects(
    () => downloadVerifiedFile({
      url,
      size: payload.length,
      sha256: sha,
      destDir: dir,
      fileName: 'r.glb',
      signal: controller.signal,
      onProgress: p => {
        seenProgress.push(p);
        if (p.state === 'downloading' && p.received > 0) {
          controller.abort();
        }
      },
      fetchImpl: async (_u, init) => new Response(
        new ReadableStream({
          start(streamController) {
            streamController.enqueue(payload.subarray(0, 2048));
            init.signal?.addEventListener('abort', () => streamController.error(new Error('aborted')), { once: true });
          },
        }),
        { status: 200, headers: { 'content-length': String(payload.length) } }
      ),
      options: { retryDelays: [] },
    }),
    err => err instanceof AssetError && err.code === 'cancelled'
  );
  assert.ok(seenProgress.some(p => p.state === 'downloading' && p.received > 0));
  const partPath = path.join(dir, `${sha}.part`);
  assert.ok(fs.existsSync(partPath), '.part should remain for resume after cancel');
  const partialSize = fs.statSync(partPath).size;
  assert.equal(partialSize, 2048);

  // Resume using 206 Range
  const seenRanges = [];
  const resumedPath = await downloadVerifiedFile({
    url,
    size: payload.length,
    sha256: sha,
    destDir: dir,
    fileName: 'r.glb',
    fetchImpl: makeRangeFetch(payload, {
      onRequest: (_u, init) => { seenRanges.push(init.headers?.Range || null); },
    }),
    options: { retryDelays: [] },
  });
  assert.deepEqual(seenRanges, [`bytes=${partialSize}-`]);
  assert.deepEqual(await fsp.readFile(resumedPath), payload);
  assert.equal(fs.existsSync(partPath), false);

  // Resume restart on 416
  const dir416 = await fsp.mkdtemp(path.join(os.tmpdir(), 'bioez-hf-416-'));
  t.after(() => fsp.rm(dir416, { recursive: true, force: true }));
  await fsp.writeFile(path.join(dir416, `${sha}.part`), Buffer.from('stale'));
  const requests416 = [];
  const out416 = await downloadVerifiedFile({
    url,
    size: payload.length,
    sha256: sha,
    destDir: dir416,
    fileName: 'r.glb',
    fetchImpl: async (_u, init) => {
      requests416.push(init.headers?.Range || null);
      if (init.headers?.Range) {
        return new Response(null, { status: 416 });
      }
      return new Response(payload, { status: 200, headers: { 'content-length': String(payload.length) } });
    },
    options: { retryDelays: [] },
  });
  assert.deepEqual(requests416, ['bytes=5-', null]);
  assert.deepEqual(await fsp.readFile(out416), payload);
});

test('downloadVerifiedArchive unpacks verified tar.gz, cleans old versions, and rejects tar path traversal', async t => {
  const workDir = await fsp.mkdtemp(path.join(os.tmpdir(), 'bioez-hf-arch-'));
  t.after(() => fsp.rm(workDir, { recursive: true, force: true }));

  // Build valid tar.gz
  const srcDir = path.join(workDir, 'src');
  await fsp.mkdir(srcDir);
  await fsp.writeFile(path.join(srcDir, 'tool-bin'), '#!/bin/sh\necho ok\n', { mode: 0o755 });
  await fsp.writeFile(path.join(srcDir, 'model.bin'), Buffer.from('model-data'));
  const tgzPath = path.join(workDir, 'pack.tar.gz');
  execFileSync(systemTar(), ['-czf', tgzPath, '-C', srcDir, 'tool-bin', 'model.bin']);
  const tgzBuf = await fsp.readFile(tgzPath);
  const sha = sha256Hex(tgzBuf);

  const destDir = path.join(workDir, 'dest');
  const staleDir = path.join(destDir, 'c'.repeat(64));
  await fsp.mkdir(staleDir, { recursive: true });
  await fsp.writeFile(path.join(staleDir, 'old.txt'), 'old');

  const home = await downloadVerifiedArchive({
    url: `https://huggingface.co/org/repo/resolve/${VALID_REV}/dictation/pack.tar.gz`,
    size: tgzBuf.length,
    unpacked: 4096,
    sha256: sha,
    destDir,
    requiredFiles: ['tool-bin', 'model.bin'],
    fetchImpl: makeRangeFetch(tgzBuf),
    options: { retryDelays: [] },
  });

  assert.equal(home, path.join(destDir, sha));
  assert.equal(JSON.parse(await fsp.readFile(path.join(home, MARKER), 'utf8')).sha256, sha);
  assert.equal(fs.existsSync(path.join(home, 'tool-bin')), true);
  assert.equal(fs.existsSync(path.join(destDir, `${sha}.part`)), false);
  assert.equal(fs.existsSync(staleDir), false, 'older sha256 sibling directory should be cleaned up');

  // Malicious tar.gz with "../escape.txt" must be rejected before extraction.
  const evilTarGz = buildRawTarGz('../escape.txt', Buffer.from('pwned'));
  const evilSha = sha256Hex(evilTarGz);
  const evilDest = path.join(workDir, 'evil-dest');
  await assert.rejects(
    () => downloadVerifiedArchive({
      url: `https://huggingface.co/org/repo/resolve/${VALID_REV}/dictation/evil.tar.gz`,
      size: evilTarGz.length,
      unpacked: 1024,
      sha256: evilSha,
      destDir: evilDest,
      requiredFiles: ['escape.txt'],
      fetchImpl: makeRangeFetch(evilTarGz),
      options: { retryDelays: [] },
    }),
    err => err instanceof AssetError && err.code === 'unpack'
  );
  assert.equal(fs.existsSync(path.join(workDir, 'escape.txt')), false);
  assert.equal(fs.existsSync(path.join(evilDest, evilSha)), false);
});

test('createModelLoader serves local GLB in dev mode and downloads verified GLB with cancel in packaged mode', async t => {
  const workDir = await fsp.mkdtemp(path.join(os.tmpdir(), 'bioez-hf-models-'));
  t.after(() => fsp.rm(workDir, { recursive: true, force: true }));

  const repoModelsDir = path.join(workDir, 'repo-models');
  const userDataDir = path.join(workDir, 'user-data');
  await fsp.mkdir(repoModelsDir, { recursive: true });
  const localBytes = Buffer.from('local-glb-bytes');
  await fsp.writeFile(path.join(repoModelsDir, 'animal-cell.glb'), localBytes);

  const remoteBytes = Buffer.from('remote-hf-glb-bytes-0123456789');
  const remoteSha = sha256Hex(remoteBytes);
  const manifestPath = path.join(workDir, 'manifest.json');
  await fsp.writeFile(manifestPath, JSON.stringify({
    schemaVersion: 1,
    repo: 'bioez/assets',
    revision: VALID_REV,
    models: {
      'animal-cell': { path: 'models/animal-cell.glb', size: remoteBytes.length, sha256: remoteSha },
    },
    dictation: {},
    tools: {},
  }));

  // Dev mode reads directly from repoModelsDir with zero network.
  let devFetchCalled = false;
  const devLoader = createModelLoader({
    userDataDir,
    repoModelsDir,
    isPackaged: false,
    manifestPath,
    fetchImpl: async () => { devFetchCalled = true; throw new Error('no network in dev'); },
  });
  const devResult = await devLoader.load('animal-cell');
  assert.equal(devResult.ok, true);
  assert.deepEqual(Buffer.from(devResult.data), localBytes);
  assert.equal(devFetchCalled, false);

  // Invalid ID is rejected.
  const badId = await devLoader.load('../etc/passwd');
  assert.equal(badId.ok, false);

  // Packaged mode downloads from HF, deduplicates concurrent calls, and supports cancel.
  const events = [];
  let fetchCalls = 0;
  const pkgLoader = createModelLoader({
    userDataDir,
    repoModelsDir,
    isPackaged: true,
    manifestPath,
    sendStatus: ev => events.push(ev),
    fetchImpl: makeRangeFetch(remoteBytes, {
      chunkSize: 8,
      delayMs: 5,
      onRequest: () => { fetchCalls++; },
    }),
    options: { retryDelays: [] },
  });

  const [r1, r2] = await Promise.all([pkgLoader.load('animal-cell'), pkgLoader.load('animal-cell')]);
  assert.equal(r1.ok, true);
  assert.equal(r2.ok, true);
  assert.deepEqual(Buffer.from(r1.data), remoteBytes);
  assert.equal(fetchCalls, 1, 'concurrent loads for same model should deduplicate');
  assert.ok(events.some(e => e.id === 'animal-cell' && e.state === 'ready'));

  // Cancel mid-download
  const cancelUserData = path.join(workDir, 'user-data-cancel');
  let cancelResult = null;
  let cancelLoader;
  cancelLoader = createModelLoader({
    userDataDir: cancelUserData,
    repoModelsDir,
    isPackaged: true,
    manifestPath,
    sendStatus: ev => {
      if (ev.state === 'downloading' && ev.received > 0 && !cancelResult) {
        cancelResult = cancelLoader.cancel('animal-cell');
      }
    },
    fetchImpl: async (_url, init) => new Response(
      new ReadableStream({
        start(controller) {
          controller.enqueue(remoteBytes.subarray(0, 4));
          init.signal?.addEventListener('abort', () => controller.error(new Error('aborted')), { once: true });
        },
      }),
      { status: 200, headers: { 'content-length': String(remoteBytes.length) } }
    ),
    options: { retryDelays: [] },
  });

  const cancelledRes = await cancelLoader.load('animal-cell');
  assert.deepEqual(cancelResult, { ok: true });
  assert.equal(cancelledRes.ok, false);
  assert.equal(cancelledRes.cancelled, true);
});

test('real local HTTP stand-in server: 3D model redirect, Range resume, 416 restart, wrong hash/size, offline, cancel, and bad archive cleanup', async t => {
  const http = require('node:http');
  const workDir = await fsp.mkdtemp(path.join(os.tmpdir(), 'bioez-hf-http-'));
  t.after(() => fsp.rm(workDir, { recursive: true, force: true }));

  const modelPayload = Buffer.alloc(65536, 0x4b);
  for (let i = 0; i < modelPayload.length; i += 257) modelPayload[i] = i % 251;
  const modelSha = sha256Hex(modelPayload);
  const badHashPayload = Buffer.from(modelPayload);
  badHashPayload[0] ^= 0xff;
  const badSizePayload = Buffer.from('too-short');
  const badTarGz = buildRawTarGz('../escape.txt', Buffer.from('nope'));
  const badTarSha = sha256Hex(badTarGz);

  let rangeHits = 0;
  let force416Once = false;
  const server = http.createServer((req, res) => {
    if (req.url === '/redirect-model') {
      res.writeHead(302, { Location: '/model.glb' });
      res.end();
      return;
    }
    if (req.url === '/model.glb') {
      const range = req.headers.range;
      if (range && force416Once) {
        force416Once = false;
        res.writeHead(416, { 'Content-Range': `bytes */${modelPayload.length}` });
        res.end();
        return;
      }
      if (range) {
        const m = /^bytes=(\d+)-$/.exec(range);
        const start = m ? Number(m[1]) : 0;
        rangeHits++;
        const slice = modelPayload.subarray(start);
        res.writeHead(206, {
          'Content-Range': `bytes ${start}-${modelPayload.length - 1}/${modelPayload.length}`,
          'Content-Length': String(slice.length),
        });
        res.end(slice);
        return;
      }
      res.writeHead(200, { 'Content-Length': String(modelPayload.length) });
      res.end(modelPayload);
      return;
    }
    if (req.url === '/bad-hash.glb') {
      res.writeHead(200, { 'Content-Length': String(badHashPayload.length) });
      res.end(badHashPayload);
      return;
    }
    if (req.url === '/bad-size.glb') {
      res.writeHead(200, { 'Content-Length': String(badSizePayload.length) });
      res.end(badSizePayload);
      return;
    }
    if (req.url === '/slow.glb') {
      res.writeHead(200, { 'Content-Length': String(modelPayload.length) });
      res.write(modelPayload.subarray(0, 1024));
      const timer = setTimeout(() => { if (!res.destroyed) res.end(modelPayload.subarray(1024)); }, 5000);
      req.on('close', () => clearTimeout(timer));
      return;
    }
    if (req.url === '/bad-archive.tar.gz') {
      res.writeHead(200, { 'Content-Length': String(badTarGz.length) });
      res.end(badTarGz);
      return;
    }
    res.writeHead(404);
    res.end();
  });

  await new Promise(resolve => server.listen(0, '127.0.0.1', resolve));
  t.after(() => new Promise(resolve => server.close(resolve)));
  const base = `http://127.0.0.1:${server.address().port}`;

  // 1. 302 redirect + full download + SHA-256 verification
  const d1 = path.join(workDir, 'd1');
  const saved1 = await downloadVerifiedFile({
    url: `${base}/redirect-model`,
    size: modelPayload.length,
    sha256: modelSha,
    destDir: d1,
    fileName: 'animal-cell.glb',
    options: { allowHttpLoopback: true, retryDelays: [] },
  });
  assert.deepEqual(await fsp.readFile(saved1), modelPayload);

  // 2. 206 Range resume from pre-existing partial file
  const d2 = path.join(workDir, 'd2');
  await fsp.mkdir(d2, { recursive: true });
  await fsp.writeFile(path.join(d2, `${modelSha}.part`), modelPayload.subarray(0, 12345));
  const saved2 = await downloadVerifiedFile({
    url: `${base}/model.glb`,
    size: modelPayload.length,
    sha256: modelSha,
    destDir: d2,
    fileName: 'resumed.glb',
    options: { allowHttpLoopback: true, retryDelays: [] },
  });
  assert.ok(rangeHits >= 1, 'should send Range header to resume');
  assert.deepEqual(await fsp.readFile(saved2), modelPayload);

  // 3. 416 restart from scratch
  const d3 = path.join(workDir, 'd3');
  await fsp.mkdir(d3, { recursive: true });
  await fsp.writeFile(path.join(d3, `${modelSha}.part`), modelPayload.subarray(0, 100));
  force416Once = true;
  const saved3 = await downloadVerifiedFile({
    url: `${base}/model.glb`,
    size: modelPayload.length,
    sha256: modelSha,
    destDir: d3,
    fileName: 'restarted.glb',
    options: { allowHttpLoopback: true, retryDelays: [] },
  });
  assert.deepEqual(await fsp.readFile(saved3), modelPayload);

  // 4. Wrong hash deletes .part
  const d4 = path.join(workDir, 'd4');
  await assert.rejects(
    () => downloadVerifiedFile({
      url: `${base}/bad-hash.glb`,
      size: modelPayload.length,
      sha256: modelSha,
      destDir: d4,
      fileName: 'bad-hash.glb',
      options: { allowHttpLoopback: true, retryDelays: [] },
    }),
    err => err instanceof AssetError && err.code === 'damaged'
  );
  assert.equal(fs.existsSync(path.join(d4, `${modelSha}.part`)), false);
  assert.equal(fs.existsSync(path.join(d4, 'bad-hash.glb')), false);

  // 5. Wrong size deletes .part
  const d5 = path.join(workDir, 'd5');
  await assert.rejects(
    () => downloadVerifiedFile({
      url: `${base}/bad-size.glb`,
      size: modelPayload.length,
      sha256: modelSha,
      destDir: d5,
      fileName: 'bad-size.glb',
      options: { allowHttpLoopback: true, retryDelays: [] },
    }),
    err => err instanceof AssetError && err.code === 'damaged'
  );
  assert.equal(fs.existsSync(path.join(d5, `${modelSha}.part`)), false);

  // 6. Mid-stream cancel over real HTTP
  const d6 = path.join(workDir, 'd6');
  const ac = new AbortController();
  await assert.rejects(
    () => downloadVerifiedFile({
      url: `${base}/slow.glb`,
      size: modelPayload.length,
      sha256: modelSha,
      destDir: d6,
      fileName: 'slow.glb',
      signal: ac.signal,
      onProgress: ev => { if (ev.state === 'downloading' && ev.received > 0) ac.abort(); },
      options: { allowHttpLoopback: true, retryDelays: [] },
    }),
    err => err instanceof AssetError && err.code === 'cancelled'
  );

  // 7. Bad archive traversal fails unpack AND removes .part
  const d7 = path.join(workDir, 'd7');
  await assert.rejects(
    () => downloadVerifiedArchive({
      url: `${base}/bad-archive.tar.gz`,
      size: badTarGz.length,
      unpacked: 4096,
      sha256: badTarSha,
      destDir: d7,
      requiredFiles: ['escape.txt'],
      options: { allowHttpLoopback: true, retryDelays: [] },
    }),
    err => err instanceof AssetError && err.code === 'unpack'
  );
  assert.equal(fs.existsSync(path.join(d7, `${badTarSha}.part`)), false);

  // 8. Offline (closed loopback port)
  const deadServer = http.createServer();
  await new Promise(resolve => deadServer.listen(0, '127.0.0.1', resolve));
  const deadPort = deadServer.address().port;
  await new Promise(resolve => deadServer.close(resolve));
  const d8 = path.join(workDir, 'd8');
  await assert.rejects(
    () => downloadVerifiedFile({
      url: `http://127.0.0.1:${deadPort}/model.glb`,
      size: modelPayload.length,
      sha256: modelSha,
      destDir: d8,
      fileName: 'offline.glb',
      options: { allowHttpLoopback: true, retryDelays: [] },
    }),
    err => err instanceof AssetError && err.code === 'offline'
  );
});
