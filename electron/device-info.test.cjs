const test = require('node:test');
const assert = require('node:assert/strict');
const { getDeviceInfo, recommendLocalModel } = require('./device-info.cjs');

test('getDeviceInfo returns local system facts with expected fields', () => {
  const info = getDeviceInfo();
  assert.equal(typeof info.platform, 'string');
  assert.equal(typeof info.arch, 'string');
  assert.equal(typeof info.osRelease, 'string');
  assert.ok(info.totalMemGB > 0);
  assert.ok(info.cpuCores >= 1);
  assert.equal(typeof info.locale, 'string');
  assert.equal(typeof info.timezone, 'string');
  assert.equal(typeof info.recommendedLocalModel, 'string');
});

test('recommendLocalModel maps memory tiers to sensible Ollama sizes', () => {
  assert.match(recommendLocalModel(4), /1B to 3B/);
  assert.match(recommendLocalModel(8), /3B to 8B/);
  assert.match(recommendLocalModel(16), /7B to 14B/);
  assert.match(recommendLocalModel(32), /14B to 32B/);
});

test('getDeviceInfo rounds total memory and respects overrides', () => {
  const info = getDeviceInfo({
    platform: 'darwin',
    arch: 'arm64',
    osRelease: '24.0.0',
    totalMemBytes: 16 * (1024 ** 3),
    cpuCores: 10,
    locale: 'en-US',
    timezone: 'America/Chicago',
  });
  assert.equal(info.totalMemGB, 16);
  assert.equal(info.cpuCores, 10);
  assert.equal(info.locale, 'en-US');
  assert.equal(info.timezone, 'America/Chicago');
  assert.match(info.recommendedLocalModel, /7B to 14B/);
});
