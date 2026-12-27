'use strict';

// Verified asset downloads from Hugging Face Hub for BioEZ (3D GLB models,
// offline dictation packs, and optional native tools). Uses only Node built-ins.

const fs = require('node:fs');
const fsp = require('node:fs/promises');
const path = require('node:path');
const { spawn } = require('node:child_process');
const { createHash, randomBytes } = require('node:crypto');

const MARKER = '.bioez-asset.json';
const TARGETS = Object.freeze({
  'darwin-arm64': 'mac-arm64',
  'darwin-x64': 'mac-x64',
  'win32-x64': 'windows-x64',
  'linux-x64': 'linux-x64',
});

const REPO_RE = /^[A-Za-z0-9._-]+\/[A-Za-z0-9._-]+$/;
const REVISION_RE = /^[0-9a-f]{40}$/;
const SHA256_RE = /^[0-9a-f]{64}$/;
const MODEL_ID_RE = /^[a-z0-9-]+$/;
const UNPACK_DIR_RE = /^\.unpack-[0-9a-f]{8}$/;
const DISK_MARGIN_BYTES = 64 * 1024 * 1024;
const MAX_REDIRECT_HOPS = 6;

const MESSAGES = Object.freeze({
  cancelled: 'Download cancelled.',
  offline: 'BioEZ could not reach the download server. Check your internet connection and try again.',
  interrupted: 'The download stopped before it finished. Check your internet connection and try again.',
  server: 'The download service is busy or not responding. Wait a moment and try again.',
  notfound: 'The requested asset could not be found in this build.',
  damaged: 'The downloaded file was damaged or failed verification, so it was deleted. Try again.',
  insecure: 'The download was stopped because the connection or redirect address was not allowed.',
  disk: 'There is not enough free disk space to save this download. Free some space and try again.',
  permission: 'BioEZ could not write to its data folder. Check folder permissions and try again.',
  unpack: 'The downloaded archive could not be unpacked safely. Try again.',
  manifest: 'Asset manifest is missing or invalid.',
  unknown: 'The download could not be completed. Try again.',
});

class AssetError extends Error {
  constructor(code, message = MESSAGES[code] || MESSAGES.unknown) {
    super(message);
    this.name = 'AssetError';
    this.code = code;
  }
}

function plainError(error) {
  if (error instanceof AssetError) return error;
  if (error?.code === 'cancelled' || error?.name === 'AbortError') {
    return new AssetError('cancelled');
  }
  if (['ENOSPC', 'EDQUOT'].includes(error?.code)) return new AssetError('disk');
  if (['EACCES', 'EPERM', 'EROFS', 'EBUSY'].includes(error?.code)) return new AssetError('permission');
  return new AssetError('unknown');
}

function currentTarget(platform = process.platform, arch = process.arch) {
  return TARGETS[`${platform}-${arch}`] || null;
}

function isPlainObject(value) {
  return !!value && typeof value === 'object' && !Array.isArray(value);
}

function isValidRepo(repo) {
  if (typeof repo !== 'string' || !REPO_RE.test(repo)) return false;
  const [owner, name] = repo.split('/');
  if (owner === '.' || owner === '..' || name === '.' || name === '..') return false;
  return true;
}

function isSafeRelPosixPath(value) {
  if (typeof value !== 'string' || !value) return false;
  if (value.startsWith('/') || value.endsWith('/')) return false;
  if (value.includes('\\') || value.includes('\0') || /\s/.test(value)) return false;
  if (/[\x00-\x1f\x7f]/.test(value)) return false;
  const parts = value.split('/');
  for (const part of parts) {
    if (!part || part === '.' || part === '..') return false;
  }
  return true;
}

function isSafeFileName(value) {
  if (typeof value !== 'string' || !value) return false;
  if (value === '.' || value === '..') return false;
  if (value.includes('/') || value.includes('\\') || value.includes('\0')) return false;
  if (/[\x00-\x1f\x7f]/.test(value)) return false;
  return true;
}

function parseManifest(raw) {
  let value = raw;
  if (typeof raw === 'string') {
    try {
      value = JSON.parse(raw);
    } catch {
      return null;
    }
  }
  if (!isPlainObject(value) || value.schemaVersion !== 1) return null;

  const repo = value.repo === undefined ? '' : value.repo;
  if (typeof repo !== 'string' || (repo !== '' && !isValidRepo(repo))) return null;

  const revision = value.revision === undefined ? '' : value.revision;
  if (typeof revision !== 'string' || (revision !== '' && !REVISION_RE.test(revision))) return null;

  const models = value.models === undefined ? {} : value.models;
  const dictation = value.dictation === undefined ? {} : value.dictation;
  const tools = value.tools === undefined ? {} : value.tools;
  if (!isPlainObject(models) || !isPlainObject(dictation) || !isPlainObject(tools)) return null;

  return {
    schemaVersion: 1,
    repo,
    revision,
    models,
    dictation,
    tools,
  };
}

function loadManifest(filePath) {
  if (typeof filePath !== 'string' || !filePath) return null;
  try {
    return parseManifest(fs.readFileSync(filePath, 'utf8'));
  } catch {
    return null;
  }
}

function resolveEntry(manifest, kind, key) {
  if (!isPlainObject(manifest) || manifest.schemaVersion !== 1) return null;
  if (!isValidRepo(manifest.repo)) return null;
  if (typeof key !== 'string' || !key) return null;

  let entry = null;
  let isArchive = false;
  if (kind === 'model') {
    if (isPlainObject(manifest.models) && Object.prototype.hasOwnProperty.call(manifest.models, key)) {
      entry = manifest.models[key];
    }
  } else if (kind === 'dictation') {
    isArchive = true;
    if (isPlainObject(manifest.dictation) && Object.prototype.hasOwnProperty.call(manifest.dictation, key)) {
      entry = manifest.dictation[key];
    }
  } else if (kind === 'primer3') {
    isArchive = true;
    const primer3 = isPlainObject(manifest.tools) ? manifest.tools.primer3 : null;
    if (isPlainObject(primer3) && Object.prototype.hasOwnProperty.call(primer3, key)) {
      entry = primer3[key];
    }
  } else {
    return null;
  }

  if (!isPlainObject(entry)) return null;

  const rev = entry.revision !== undefined && entry.revision !== '' ? entry.revision : manifest.revision;
  if (typeof rev !== 'string' || !REVISION_RE.test(rev)) return null;
  if (!isSafeRelPosixPath(entry.path)) return null;
  if (!Number.isSafeInteger(entry.size) || entry.size <= 0) return null;
  if (typeof entry.sha256 !== 'string' || !SHA256_RE.test(entry.sha256)) return null;

  if (isArchive) {
    if (!Number.isSafeInteger(entry.unpacked) || entry.unpacked <= 0) return null;
  }

  const url = `https://huggingface.co/${manifest.repo}/resolve/${rev}/${entry.path}`;
  return {
    kind,
    key,
    repo: manifest.repo,
    revision: rev,
    path: entry.path,
    size: entry.size,
    sha256: entry.sha256,
    ...(isArchive ? { unpacked: entry.unpacked } : {}),
    url,
  };
}

function isHfHostname(hostname) {
  const host = String(hostname || '').toLowerCase();
  if (!host || host.startsWith('.') || host.endsWith('.') || host.includes('..')) return false;
  return (
    host === 'huggingface.co' ||
    host === 'hf.co' ||
    host.endsWith('.huggingface.co') ||
    host.endsWith('.hf.co')
  );
}

function isAllowedHfUrl(rawUrl, { allowHttpLoopback = false } = {}) {
  let url;
  try {
    url = new URL(String(rawUrl));
  } catch {
    return false;
  }
  if (url.username || url.password) return false;
  const host = url.hostname.toLowerCase();
  const isLoopback = host === '127.0.0.1' || host === 'localhost';

  if (url.protocol === 'https:') {
    return isHfHostname(host) || (allowHttpLoopback && isLoopback);
  }
  if (allowHttpLoopback && url.protocol === 'http:' && isLoopback) {
    return true;
  }
  return false;
}

function systemTar(platform = process.platform, env = process.env) {
  if (platform === 'win32') {
    return path.win32.join(env.SystemRoot || env.SYSTEMROOT || 'C:\\Windows', 'System32', 'tar.exe');
  }
  return fs.existsSync('/usr/bin/tar') ? '/usr/bin/tar' : '/bin/tar';
}

function getHeader(headers, name) {
  if (!headers) return null;
  if (typeof headers.get === 'function') return headers.get(name);
  const lower = name.toLowerCase();
  for (const [k, v] of Object.entries(headers)) {
    if (k.toLowerCase() === lower) return String(v);
  }
  return null;
}

function isPathInside(parentReal, childReal) {
  const rel = path.relative(parentReal, childReal);
  return !!rel && !rel.startsWith('..') && !path.isAbsolute(rel);
}

function isInstalledArchive(dir, sha256, requiredFiles = []) {
  if (!dir || typeof sha256 !== 'string' || !SHA256_RE.test(sha256)) return false;
  if (!Array.isArray(requiredFiles)) return false;
  try {
    const marker = JSON.parse(fs.readFileSync(path.join(dir, MARKER), 'utf8'));
    if (marker?.version !== 1 || marker?.sha256 !== sha256) return false;
    const realDir = fs.realpathSync(dir);
    for (const rel of requiredFiles) {
      if (!isSafeRelPosixPath(rel)) return false;
      const full = path.join(dir, ...rel.split('/'));
      const lst = fs.lstatSync(full);
      if (lst.isSymbolicLink() || !lst.isFile()) return false;
      const realFull = fs.realpathSync(full);
      if (!isPathInside(realDir, realFull)) return false;
    }
    return true;
  } catch {
    return false;
  }
}

async function sizeOf(filePath) {
  try {
    return (await fsp.stat(filePath)).size;
  } catch (error) {
    if (error?.code === 'ENOENT') return 0;
    throw error;
  }
}

function throwIfCancelled(signal) {
  if (signal?.aborted) {
    throw new AssetError('cancelled');
  }
}

function pauseWithSignal(ms, signal) {
  return new Promise((resolve, reject) => {
    if (signal?.aborted) {
      reject(new AssetError('cancelled'));
      return;
    }
    const onAbort = () => {
      clearTimeout(timer);
      reject(new AssetError('cancelled'));
    };
    const timer = setTimeout(() => {
      signal?.removeEventListener('abort', onAbort);
      resolve();
    }, ms);
    signal?.addEventListener('abort', onAbort, { once: true });
  });
}

async function verifyFile({ filePath, size, sha256, signal, onProgress }) {
  throwIfCancelled(signal);
  let actualSize;
  try {
    const st = await fsp.stat(filePath);
    if (!st.isFile()) return false;
    actualSize = st.size;
  } catch {
    return false;
  }
  if (actualSize !== size) return false;

  const hash = createHash('sha256');
  let done = 0;
  onProgress?.({ state: 'checking', percent: 0, received: 0, total: size });
  const stream = fs.createReadStream(filePath, { highWaterMark: 1 << 20 });
  const onAbort = () => stream.destroy(new AssetError('cancelled'));
  signal?.addEventListener('abort', onAbort, { once: true });
  try {
    for await (const chunk of stream) {
      throwIfCancelled(signal);
      hash.update(chunk);
      done += chunk.length;
      onProgress?.({
        state: 'checking',
        percent: Math.min(100, Math.floor((done * 100) / size)),
        received: done,
        total: size,
      });
    }
  } catch (error) {
    throwIfCancelled(signal);
    throw error;
  } finally {
    signal?.removeEventListener('abort', onAbort);
  }
  return hash.digest('hex') === sha256;
}

async function fetchWithManualRedirects({ url: rawUrl, from, signal, fetchImpl, allowHttpLoopback }) {
  if (!isAllowedHfUrl(rawUrl, { allowHttpLoopback })) {
    throw new AssetError('insecure');
  }
  let currentUrl = new URL(String(rawUrl));
  for (let hop = 0; hop < MAX_REDIRECT_HOPS; hop++) {
    if (!isAllowedHfUrl(currentUrl.href, { allowHttpLoopback })) {
      throw new AssetError('insecure');
    }
    const headers = {
      'Accept-Encoding': 'identity',
      ...(from > 0 ? { Range: `bytes=${from}-` } : {}),
    };
    const response = await fetchImpl(currentUrl.href, {
      redirect: 'manual',
      signal,
      headers,
    });
    if (![301, 302, 303, 307, 308].includes(response.status)) {
      return response;
    }
    await response.body?.cancel?.().catch(() => {});
    const location = getHeader(response.headers, 'location');
    if (!location) throw new AssetError('server');
    let nextUrl;
    try {
      nextUrl = new URL(location, currentUrl);
    } catch {
      throw new AssetError('server');
    }
    if (!isAllowedHfUrl(nextUrl.href, { allowHttpLoopback })) {
      throw new AssetError('insecure');
    }
    currentUrl = nextUrl;
  }
  throw new AssetError('server');
}

async function defaultFreeSpace(folder) {
  const stats = await fsp.statfs(folder);
  return stats.bavail * stats.bsize;
}

async function downloadToPart({
  url,
  size,
  sha256,
  destDir,
  partPath,
  signal,
  fetchImpl = (...args) => fetch(...args),
  onProgress,
  options = {},
  extraNeeded = 0,
}) {
  const {
    allowHttpLoopback = false,
    stallMs = 30_000,
    retryDelays = [1000, 3000],
    freeSpace = defaultFreeSpace,
    margin = DISK_MARGIN_BYTES,
  } = options;

  throwIfCancelled(signal);
  await fsp.mkdir(destDir, { recursive: true });

  const saved = Math.min(await sizeOf(partPath), size);
  const needed = (size - saved) + extraNeeded + margin;
  const free = await freeSpace(destDir).catch(() => Infinity);
  if (free < needed) {
    throw new AssetError('disk');
  }

  const report = (state, received) => {
    onProgress?.({
      state,
      percent: Math.min(100, Math.floor((received * 100) / size)),
      received,
      total: size,
    });
  };

  async function fetchOnce() {
    throwIfCancelled(signal);
    let from = await sizeOf(partPath);
    if (from > size) {
      await fsp.rm(partPath, { force: true });
      from = 0;
    }
    if (from === size) return;

    const attempt = new AbortController();
    const combinedSignal = signal ? AbortSignal.any([signal, attempt.signal]) : attempt.signal;
    let stallTimer = null;
    const resetStall = () => {
      clearTimeout(stallTimer);
      stallTimer = setTimeout(() => attempt.abort(new AssetError('interrupted')), stallMs);
    };

    let file = null;
    let response = null;
    let started = false;
    try {
      report('downloading', from);
      resetStall();
      response = await fetchWithManualRedirects({
        url,
        from,
        signal: combinedSignal,
        fetchImpl,
        allowHttpLoopback,
      });

      const isValidContentRange = () => {
        const rawRange = getHeader(response.headers, 'content-range') || '';
        const match = /^bytes (\d+)-(\d+)\/(\d+|\*)$/.exec(rawRange);
        if (!match) return false;
        const start = Number(match[1]);
        const end = Number(match[2]);
        const total = match[3] === '*' ? size : Number(match[3]);
        return start === from && end >= start && end < size && total === size;
      };

      if (from > 0 && (response.status === 416 || (response.status === 206 && !isValidContentRange()))) {
        await response.body?.cancel?.().catch(() => {});
        await fsp.rm(partPath, { force: true });
        from = 0;
        resetStall();
        response = await fetchWithManualRedirects({
          url,
          from: 0,
          signal: combinedSignal,
          fetchImpl,
          allowHttpLoopback,
        });
      }

      if ([401, 403, 404, 410].includes(response.status)) {
        await response.body?.cancel?.().catch(() => {});
        throw new AssetError('notfound');
      }
      if (response.status !== 200 && !(from > 0 && response.status === 206)) {
        await response.body?.cancel?.().catch(() => {});
        throw new AssetError('server');
      }
      if (response.status === 200) {
        from = 0;
        const lengthHeader = getHeader(response.headers, 'content-length');
        const encodingHeader = getHeader(response.headers, 'content-encoding');
        if (lengthHeader !== null && !encodingHeader && Number(lengthHeader) !== size) {
          await response.body?.cancel?.().catch(() => {});
          await fsp.rm(partPath, { force: true }).catch(() => {});
          throw new AssetError('damaged');
        }
      }
      if (!response.body) {
        throw new AssetError('server');
      }

      started = true;
      file = await fsp.open(partPath, from > 0 ? 'r+' : 'w');
      let received = from;
      report('downloading', received);

      for await (const chunk of response.body) {
        clearTimeout(stallTimer);
        throwIfCancelled(signal);
        const buf = Buffer.isBuffer(chunk) ? chunk : Buffer.from(chunk);
        if (received + buf.length > size) {
          await file.close().catch(() => {});
          file = null;
          await fsp.rm(partPath, { force: true }).catch(() => {});
          throw new AssetError('damaged');
        }
        for (let offset = 0; offset < buf.length; ) {
          const { bytesWritten } = await file.write(buf, offset, buf.length - offset, received + offset);
          offset += bytesWritten;
        }
        received += buf.length;
        report('downloading', received);
        resetStall();
      }

      throwIfCancelled(signal);
      if (received < size) {
        throw new AssetError('interrupted');
      }
    } catch (error) {
      throwIfCancelled(signal);
      if (error instanceof AssetError) {
        if (error.code === 'damaged') {
          await file?.close().catch(() => {});
          file = null;
          await fsp.rm(partPath, { force: true }).catch(() => {});
        }
        throw error;
      }
      if (['ENOSPC', 'EDQUOT', 'EACCES', 'EPERM', 'EROFS', 'EBUSY'].includes(error?.code)) {
        throw plainError(error);
      }
      throw new AssetError(started ? 'interrupted' : 'offline');
    } finally {
      clearTimeout(stallTimer);
      attempt.abort();
      await file?.close().catch(() => {});
    }
  }

  async function downloadWithRetries() {
    let best = await sizeOf(partPath);
    for (let failures = 0; ; ) {
      try {
        await fetchOnce();
        return;
      } catch (error) {
        throwIfCancelled(signal);
        if (error?.code === 'damaged') {
          await fsp.rm(partPath, { force: true }).catch(() => {});
          throw error;
        }
        if (!['offline', 'interrupted', 'server'].includes(error?.code)) {
          throw error;
        }
        const now = await sizeOf(partPath);
        if (now > best) {
          best = now;
          failures = 0;
        }
        if (failures >= retryDelays.length) {
          throw error;
        }
        await pauseWithSignal(retryDelays[failures++], signal);
      }
    }
  }

  for (let resumed = (await sizeOf(partPath)) > 0; ; resumed = false) {
    await downloadWithRetries();
    throwIfCancelled(signal);
    const verified = await verifyFile({ filePath: partPath, size, sha256, signal, onProgress });
    if (verified) return;
    await fsp.rm(partPath, { force: true }).catch(() => {});
    if (!resumed) {
      throw new AssetError('damaged');
    }
  }
}

async function renameWithRetry(src, dest, signal) {
  for (let attempt = 0; ; attempt++) {
    try {
      await fsp.rename(src, dest);
      return;
    } catch (error) {
      if (attempt >= 20 || !['EPERM', 'EACCES', 'EBUSY'].includes(error?.code)) {
        throw error;
      }
      await pauseWithSignal(250, signal);
    }
  }
}

async function downloadVerifiedFile({
  url,
  size,
  sha256,
  destDir,
  fileName,
  signal,
  fetchImpl,
  onProgress,
  options = {},
}) {
  if (!isSafeFileName(fileName)) throw new AssetError('manifest');
  if (!Number.isSafeInteger(size) || size <= 0 || typeof sha256 !== 'string' || !SHA256_RE.test(sha256)) {
    throw new AssetError('manifest');
  }
  const finalPath = path.join(destDir, fileName);
  const partPath = path.join(destDir, `${sha256}.part`);

  if (await verifyFile({ filePath: finalPath, size, sha256, signal })) {
    return finalPath;
  }

  await downloadToPart({
    url,
    size,
    sha256,
    destDir,
    partPath,
    signal,
    fetchImpl,
    onProgress,
    options,
  });

  throwIfCancelled(signal);
  await renameWithRetry(partPath, finalPath, signal);
  if (fs.existsSync(partPath)) {
    await fsp.rm(partPath, { force: true }).catch(() => {});
  }
  return finalPath;
}

function isSafeTarEntry(rawEntry) {
  const cleaned = String(rawEntry || '').replace(/\r$/, '');
  if (!cleaned) return true;
  if (cleaned.startsWith('/') || cleaned.startsWith('\\')) return false;
  if (cleaned.includes('\\') || cleaned.includes('\0')) return false;
  if (/^[A-Za-z]:/.test(cleaned)) return false;
  const parts = cleaned.split('/');
  for (const part of parts) {
    if (part === '..') return false;
  }
  return true;
}

function runTar(tarBin, args, { cwd, signal }) {
  return new Promise((resolve, reject) => {
    throwIfCancelled(signal);
    const env = { ...process.env };
    delete env.TAR_OPTIONS;
    const child = spawn(tarBin, args, {
      cwd,
      env,
      stdio: ['ignore', 'pipe', 'pipe'],
      windowsHide: true,
    });
    let stdout = '';
    let stderr = '';
    const onAbort = () => {
      try { child.kill('SIGKILL'); } catch {}
    };
    signal?.addEventListener('abort', onAbort, { once: true });
    child.stdout.on('data', chunk => {
      if (stdout.length < 4 * 1024 * 1024) stdout += chunk.toString('utf8');
    });
    child.stderr.on('data', chunk => {
      if (stderr.length < 20_000) stderr += chunk.toString('utf8');
    });
    child.on('error', () => {
      signal?.removeEventListener('abort', onAbort);
      reject(new AssetError('unpack'));
    });
    child.on('close', code => {
      signal?.removeEventListener('abort', onAbort);
      if (signal?.aborted) {
        reject(new AssetError('cancelled'));
      } else if (code === 0) {
        resolve({ stdout, stderr });
      } else if (/no space left|not enough space|disk quota/i.test(stderr)) {
        reject(new AssetError('disk'));
      } else {
        reject(new AssetError('unpack'));
      }
    });
  });
}

async function assertNoEscapingSymlinks(rootDir, currentDir, realRoot) {
  const entries = await fsp.readdir(currentDir, { withFileTypes: true });
  for (const entry of entries) {
    const full = path.join(currentDir, entry.name);
    const lst = await fsp.lstat(full);
    if (lst.isSymbolicLink()) {
      let targetReal;
      try {
        targetReal = await fsp.realpath(full);
      } catch {
        throw new AssetError('unpack');
      }
      if (!isPathInside(realRoot, targetReal)) {
        throw new AssetError('unpack');
      }
    } else if (lst.isDirectory()) {
      await assertNoEscapingSymlinks(rootDir, full, realRoot);
    }
  }
}

async function downloadVerifiedArchive({
  url,
  size,
  unpacked,
  sha256,
  destDir,
  requiredFiles = [],
  signal,
  fetchImpl,
  onProgress,
  options = {},
}) {
  if (!Number.isSafeInteger(size) || size <= 0 || !Number.isSafeInteger(unpacked) || unpacked <= 0) {
    throw new AssetError('manifest');
  }
  if (typeof sha256 !== 'string' || !SHA256_RE.test(sha256)) {
    throw new AssetError('manifest');
  }
  if (!Array.isArray(requiredFiles) || requiredFiles.some(f => !isSafeRelPosixPath(f))) {
    throw new AssetError('manifest');
  }

  const homeDir = path.join(destDir, sha256);
  const partPath = path.join(destDir, `${sha256}.part`);
  if (isInstalledArchive(homeDir, sha256, requiredFiles)) {
    return homeDir;
  }

  await fsp.mkdir(destDir, { recursive: true });
  for (const entry of await fsp.readdir(destDir, { withFileTypes: true }).catch(() => [])) {
    if (entry.isDirectory() && UNPACK_DIR_RE.test(entry.name)) {
      await fsp.rm(path.join(destDir, entry.name), { recursive: true, force: true, maxRetries: 3 }).catch(() => {});
    }
  }

  await downloadToPart({
    url,
    size,
    sha256,
    destDir,
    partPath,
    signal,
    fetchImpl,
    onProgress,
    options,
    extraNeeded: unpacked,
  });

  throwIfCancelled(signal);
  onProgress?.({ state: 'unpacking' });

  const tarBin = options.tar || systemTar(options.platform || process.platform);
  const unpackDir = path.join(destDir, '.unpack-' + randomBytes(4).toString('hex'));
  await fsp.mkdir(unpackDir, { recursive: true });
  const sourceArg = '../' + path.basename(partPath);

  try {
    const listed = await runTar(tarBin, ['-tzf', sourceArg], { cwd: unpackDir, signal });
    for (const line of listed.stdout.split('\n')) {
      if (!isSafeTarEntry(line)) {
        throw new AssetError('unpack');
      }
    }

    await runTar(tarBin, ['-xzf', sourceArg], { cwd: unpackDir, signal });
    const realUnpackDir = await fsp.realpath(unpackDir);
    await assertNoEscapingSymlinks(unpackDir, unpackDir, realUnpackDir);

    for (const rel of requiredFiles) {
      const full = path.join(unpackDir, ...rel.split('/'));
      const lst = await fsp.lstat(full).catch(() => null);
      if (!lst || lst.isSymbolicLink() || !lst.isFile()) {
        throw new AssetError('unpack');
      }
      const realFull = await fsp.realpath(full).catch(() => null);
      if (!realFull || !isPathInside(realUnpackDir, realFull)) {
        throw new AssetError('unpack');
      }
    }

    const markerHandle = await fsp.open(path.join(unpackDir, MARKER), 'w');
    try {
      await markerHandle.writeFile(JSON.stringify({ version: 1, sha256 }));
      await markerHandle.sync();
    } finally {
      await markerHandle.close();
    }

    throwIfCancelled(signal);
    await fsp.rm(path.join(homeDir, MARKER), { force: true }).catch(() => {});
    await fsp.rm(homeDir, { recursive: true, force: true, maxRetries: 5, retryDelay: 200 }).catch(() => {});
    await renameWithRetry(unpackDir, homeDir, signal);
  } catch (error) {
    await fsp.rm(unpackDir, { recursive: true, force: true, maxRetries: 3 }).catch(() => {});
    if (error?.code !== 'cancelled') {
      await fsp.rm(partPath, { force: true }).catch(() => {});
    }
    throw error;
  }

  await fsp.rm(partPath, { force: true }).catch(() => {});
  for (const entry of await fsp.readdir(destDir, { withFileTypes: true }).catch(() => [])) {
    if (entry.isDirectory() && SHA256_RE.test(entry.name) && entry.name !== sha256) {
      await fsp.rm(path.join(destDir, entry.name), { recursive: true, force: true, maxRetries: 3 }).catch(() => {});
    }
  }
  return homeDir;
}

function createModelLoader({
  userDataDir,
  repoModelsDir,
  isPackaged = false,
  manifestPath,
  fetchImpl,
  options = {},
  sendStatus = () => {},
}) {
  const inFlight = new Map();
  let disposed = false;

  const emit = payload => {
    if (!disposed) sendStatus(payload);
  };

  async function load(id) {
    if (typeof id !== 'string' || !MODEL_ID_RE.test(id)) {
      return { ok: false, message: 'Invalid 3D model identifier.' };
    }

    if (!isPackaged && repoModelsDir) {
      const localPath = path.join(repoModelsDir, `${id}.glb`);
      try {
        const st = await fsp.stat(localPath);
        if (st.isFile()) {
          const buf = await fsp.readFile(localPath);
          return {
            ok: true,
            data: new Uint8Array(buf.buffer, buf.byteOffset, buf.byteLength),
          };
        }
      } catch {
        // Fall through to manifest lookup when local file is absent.
      }
    }

    const existing = inFlight.get(id);
    if (existing && !existing.controller.signal.aborted) return existing.promise;

    const manifest = loadManifest(manifestPath);
    const entry = manifest ? resolveEntry(manifest, 'model', id) : null;
    if (!entry) {
      return { ok: false, message: 'This 3D model is not available to download in this build.' };
    }

    const controller = new AbortController();
    const destDir = path.join(userDataDir, 'hf-assets', 'models');

    const promise = (async () => {
      try {
        const filePath = await downloadVerifiedFile({
          url: entry.url,
          size: entry.size,
          sha256: entry.sha256,
          destDir,
          fileName: `${id}.glb`,
          signal: controller.signal,
          fetchImpl,
          onProgress: progress => {
            emit({
              id,
              state: progress.state,
              percent: progress.percent,
              received: progress.received,
              total: progress.total ?? entry.size,
            });
          },
          options,
        });
        const buf = await fsp.readFile(filePath);
        emit({
          id,
          state: 'ready',
          percent: 100,
          received: entry.size,
          total: entry.size,
        });
        return {
          ok: true,
          data: new Uint8Array(buf.buffer, buf.byteOffset, buf.byteLength),
        };
      } catch (error) {
        if (controller.signal.aborted || error?.code === 'cancelled') {
          emit({ id, state: 'cancelled', message: 'Download cancelled.' });
          return { ok: false, cancelled: true, message: 'Download cancelled.' };
        }
        const message = plainError(error).message;
        emit({ id, state: 'error', message });
        return { ok: false, message };
      } finally {
        if (inFlight.get(id)?.controller === controller) {
          inFlight.delete(id);
        }
      }
    })();

    inFlight.set(id, { promise, controller });
    return promise;
  }

  function cancel(id) {
    const entry = inFlight.get(id);
    if (!entry) return { ok: false };
    inFlight.delete(id);
    entry.controller.abort(new AssetError('cancelled'));
    return { ok: true };
  }

  function dispose() {
    disposed = true;
    for (const { controller } of inFlight.values()) {
      controller.abort(new AssetError('cancelled'));
    }
    inFlight.clear();
  }

  return { load, cancel, dispose };
}

module.exports = {
  MARKER,
  TARGETS,
  MESSAGES,
  AssetError,
  plainError,
  currentTarget,
  isSafeRelPosixPath,
  parseManifest,
  loadManifest,
  resolveEntry,
  isAllowedHfUrl,
  isInstalledArchive,
  systemTar,
  downloadVerifiedFile,
  downloadVerifiedArchive,
  createModelLoader,
};
