const test = require('node:test');
const assert = require('node:assert/strict');
const fs = require('node:fs');
const fsp = require('node:fs/promises');
const os = require('node:os');
const path = require('node:path');
const { writeAtomic, writeAtomicSync } = require('./atomic-write.cjs');

test('writeAtomic writes and replaces atomically with requested mode and no temp leftovers', async t => {
  const dir = await fsp.mkdtemp(path.join(os.tmpdir(), 'bioez-atomic-'));
  t.after(() => fsp.rm(dir, { recursive: true, force: true }));
  const target = path.join(dir, 'nested', 'profile.json');

  await writeAtomic(target, JSON.stringify({ name: 'Ada' }), { mode: 0o600 });
  assert.equal(await fsp.readFile(target, 'utf8'), '{"name":"Ada"}');
  if (process.platform !== 'win32') {
    assert.equal((await fsp.stat(target)).mode & 0o777, 0o600);
  }
  assert.deepEqual(await fsp.readdir(path.dirname(target)), ['profile.json']);

  const bytes = Buffer.from([1, 2, 3, 4]);
  await writeAtomic(target, bytes, { mode: 0o600 });
  assert.deepEqual(await fsp.readFile(target), bytes);
  assert.deepEqual(await fsp.readdir(path.dirname(target)), ['profile.json']);
});

test('writeAtomicSync writes atomically and cleans up temp file when rename fails', async t => {
  const dir = await fsp.mkdtemp(path.join(os.tmpdir(), 'bioez-atomic-sync-'));
  t.after(() => fsp.rm(dir, { recursive: true, force: true }));
  const target = path.join(dir, 'bioez.json');

  writeAtomicSync(target, '{"key":"ok"}', { mode: 0o600 });
  assert.equal(fs.readFileSync(target, 'utf8'), '{"key":"ok"}');
  if (process.platform !== 'win32') {
    assert.equal(fs.statSync(target).mode & 0o777, 0o600);
  }
  assert.deepEqual(fs.readdirSync(dir), ['bioez.json']);

  // Target path is a directory, so rename fails and temp file must be removed.
  const blocked = path.join(dir, 'dir-target');
  fs.mkdirSync(blocked);
  assert.throws(() => writeAtomicSync(blocked, 'data', { mode: 0o600 }));
  await assert.rejects(() => writeAtomic(blocked, 'data', { mode: 0o600 }));
  assert.deepEqual(fs.readdirSync(dir).sort(), ['bioez.json', 'dir-target']);
});
