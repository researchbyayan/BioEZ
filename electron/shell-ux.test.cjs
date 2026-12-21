const test = require('node:test');
const assert = require('node:assert/strict');
const fs = require('node:fs');
const os = require('node:os');
const path = require('node:path');
const { clampZoom, readWindowState } = require('./shell-ux.cjs');

test('clampZoom bounds zoom values cleanly', () => {
  assert.equal(clampZoom(0.2), 0.75);
  assert.equal(clampZoom(3.0), 1.6);
  assert.equal(clampZoom(1.15), 1.15);
  assert.equal(clampZoom('bad'), 1);
});

test('readWindowState restores visible bounds and drops off-screen coordinates', () => {
  const dir = fs.mkdtempSync(path.join(os.tmpdir(), 'bioez-winstate-'));
  const file = path.join(dir, 'window-state.json');
  const displays = [{ workArea: { x: 0, y: 0, width: 1440, height: 900 } }];
  const area = { width: 1440, height: 900 };

  fs.writeFileSync(file, JSON.stringify({ x: 100, y: 80, width: 1100, height: 760, zoom: 1.2, maximized: true }));
  const restored = readWindowState(file, displays, area);
  assert.equal(restored.x, 100);
  assert.equal(restored.y, 80);
  assert.equal(restored.width, 1100);
  assert.equal(restored.height, 760);
  assert.equal(restored.zoom, 1.2);
  assert.equal(restored.maximized, true);

  fs.writeFileSync(file, JSON.stringify({ x: 5000, y: 5000, width: 500, height: 400, zoom: 0.9 }));
  const clamped = readWindowState(file, displays, area);
  assert.equal(clamped.x, undefined);
  assert.equal(clamped.y, undefined);
  assert.equal(clamped.width, 840);
  assert.equal(clamped.height, 620);
  assert.equal(clamped.zoom, 0.9);
  fs.rmSync(dir, { recursive: true, force: true });
});
