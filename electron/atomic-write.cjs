'use strict';
const { randomBytes } = require('node:crypto');
const fs = require('node:fs');
const fsp = require('node:fs/promises');
const path = require('node:path');

function tempPath(filePath) {
  const dir = path.dirname(filePath);
  const base = path.basename(filePath);
  return path.join(dir, `.${base}.${process.pid}.${randomBytes(6).toString('hex')}.tmp`);
}

async function writeAtomic(filePath, data, options = {}) {
  const mode = typeof options === 'number' ? options : options?.mode;
  const encoding = typeof options === 'string' ? options : options?.encoding;
  await fsp.mkdir(path.dirname(filePath), { recursive: true });
  const tmp = tempPath(filePath);
  let handle = null;
  try {
    handle = await fsp.open(tmp, 'wx', mode ?? 0o666);
    if (typeof data === 'string') {
      await handle.writeFile(data, encoding || 'utf8');
    } else {
      await handle.writeFile(data);
    }
    if (mode !== undefined) {
      await handle.chmod(mode).catch(() => {});
    }
    await handle.sync();
    await handle.close();
    handle = null;
    await fsp.rename(tmp, filePath);
  } catch (error) {
    if (handle) {
      await handle.close().catch(() => {});
    }
    await fsp.unlink(tmp).catch(() => {});
    throw error;
  }
}

function writeAtomicSync(filePath, data, options = {}) {
  const mode = typeof options === 'number' ? options : options?.mode;
  const encoding = typeof options === 'string' ? options : options?.encoding;
  fs.mkdirSync(path.dirname(filePath), { recursive: true });
  const tmp = tempPath(filePath);
  let fd = null;
  try {
    fd = fs.openSync(tmp, 'wx', mode ?? 0o666);
    const buf = Buffer.isBuffer(data)
      ? data
      : typeof data === 'string'
        ? Buffer.from(data, encoding || 'utf8')
        : Buffer.from(data);
    let offset = 0;
    while (offset < buf.length) {
      offset += fs.writeSync(fd, buf, offset, buf.length - offset);
    }
    if (mode !== undefined) {
      try { fs.fchmodSync(fd, mode); } catch {}
    }
    fs.fsyncSync(fd);
    fs.closeSync(fd);
    fd = null;
    fs.renameSync(tmp, filePath);
  } catch (error) {
    if (fd !== null) {
      try { fs.closeSync(fd); } catch {}
    }
    try { fs.unlinkSync(tmp); } catch {}
    throw error;
  }
}

module.exports = { writeAtomic, writeAtomicSync };
