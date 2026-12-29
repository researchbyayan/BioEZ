const { test } = require('node:test');
const assert = require('node:assert/strict');
const { EventEmitter } = require('node:events');
const { readFileSync } = require('node:fs');
const vm = require('node:vm');

test('watchBackdrop emits dark once without spawning osascript/sips and stops after close', () => {
  const window = new EventEmitter();
  window.webContents = new EventEmitter();
  window.isDestroyed = () => false;
  window.getBounds = () => ({ x: 0, y: 0, width: 800, height: 600 });
  let spawnCalls = 0;
  let intervalCalls = 0;
  const sent = [];
  const context = {
    module: { exports: {} },
    process: { platform: 'darwin' },
    setTimeout: () => 1,
    clearTimeout: () => {},
    setInterval: () => { intervalCalls++; return 1; },
    clearInterval: () => {},
    require: name => {
      if (name === 'node:child_process') {
        return { execFile: () => { spawnCalls++; } };
      }
      return require(name);
    },
  };
  vm.runInNewContext(readFileSync(require.resolve('./backdrop.cjs'), 'utf8'), context);
  context.module.exports.watchBackdrop(window, value => sent.push(value));

  window.emit('moved');
  window.emit('resize');
  window.emit('focus');
  assert.equal(spawnCalls, 0);
  assert.equal(intervalCalls, 0);
  assert.deepEqual(sent, []);

  window.webContents.emit('did-finish-load');
  window.webContents.emit('did-finish-load');
  assert.deepEqual(sent, ['dark']);
  assert.equal(spawnCalls, 0);

  window.emit('closed');
  window.webContents.emit('did-finish-load');
  assert.deepEqual(sent, ['dark']);
  assert.equal(spawnCalls, 0);
});

test('watchBackdrop does not touch destroyed BrowserWindow.webContents on closed', () => {
  const window = new EventEmitter();
  const contents = new EventEmitter();
  let destroyed = false;
  contents.isDestroyed = () => destroyed;
  Object.defineProperty(window, 'webContents', {
    get() {
      if (destroyed) throw new TypeError('Object has been destroyed');
      return contents;
    },
  });
  window.isDestroyed = () => destroyed;
  const { watchBackdrop } = require('./backdrop.cjs');
  const sent = [];
  watchBackdrop(window, value => sent.push(value));
  destroyed = true;
  assert.doesNotThrow(() => window.emit('closed'));
  assert.deepEqual(sent, []);
});
