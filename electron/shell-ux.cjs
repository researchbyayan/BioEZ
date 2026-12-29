const fs = require('node:fs');
const path = require('node:path');

const MIN_WIDTH = 840;
const MIN_HEIGHT = 620;
const MIN_ZOOM = 0.75;
const MAX_ZOOM = 1.6;
const DEFAULT_ZOOM = 1.0;

function clampZoom(value) {
  const num = Number(value);
  if (!Number.isFinite(num)) return DEFAULT_ZOOM;
  return Math.round(Math.min(MAX_ZOOM, Math.max(MIN_ZOOM, num)) * 100) / 100;
}

function readWindowState(file, displays, primaryArea) {
  const fallback = {
    width: Math.min(1320, Math.max(MIN_WIDTH, primaryArea.width - 40)),
    height: Math.min(900, Math.max(MIN_HEIGHT, primaryArea.height - 40)),
    zoom: DEFAULT_ZOOM,
    maximized: false,
  };
  try {
    const saved = JSON.parse(fs.readFileSync(file, 'utf8'));
    const width = Number.isFinite(saved.width) ? Math.max(MIN_WIDTH, Math.round(saved.width)) : fallback.width;
    const height = Number.isFinite(saved.height) ? Math.max(MIN_HEIGHT, Math.round(saved.height)) : fallback.height;
    const zoom = clampZoom(saved.zoom);
    const maximized = !!saved.maximized;
    if (Number.isFinite(saved.x) && Number.isFinite(saved.y)) {
      const visible = displays.some(d => {
        const a = d.workArea;
        return saved.x + 80 > a.x && saved.x < a.x + a.width - 80 && saved.y + 80 > a.y && saved.y < a.y + a.height - 80;
      });
      if (visible) return { x: Math.round(saved.x), y: Math.round(saved.y), width, height, zoom, maximized };
    }
    return { width, height, zoom, maximized };
  } catch {
    return fallback;
  }
}

function writeWindowState(file, state) {
  try {
    fs.writeFileSync(file, JSON.stringify(state, null, 2));
  } catch { /* non-fatal */ }
}

function attachWindowState(win, file, screen) {
  let saveTimer;
  let currentZoom = DEFAULT_ZOOM;
  const save = () => {
    if (!win || win.isDestroyed()) return;
    const maximized = win.isMaximized();
    const bounds = maximized ? win.getNormalBounds() : win.getBounds();
    writeWindowState(file, { ...bounds, zoom: currentZoom, maximized });
  };
  const scheduleSave = () => {
    clearTimeout(saveTimer);
    saveTimer = setTimeout(save, 300);
  };
  win.on('resize', scheduleSave);
  win.on('move', scheduleSave);
  win.on('close', save);
  return {
    setZoom(value) {
      currentZoom = clampZoom(value);
      if (win && !win.isDestroyed()) win.webContents.setZoomFactor(currentZoom);
      scheduleSave();
      return currentZoom;
    },
    getZoom() {
      return currentZoom;
    },
    initZoom(value) {
      currentZoom = clampZoom(value);
    },
    save,
  };
}

function createAppTray({ Tray, Menu, nativeImage, root, onShow, onNewChat, onReport, onQuit }) {
  try {
    const candidates = [
      path.join(root, 'build', 'icon.png'),
      path.join(root, 'assets', 'icon.png'),
    ];
    let img = null;
    for (const candidate of candidates) {
      if (fs.existsSync(candidate)) {
        const loaded = nativeImage.createFromPath(candidate);
        if (!loaded.isEmpty()) {
          img = loaded.resize({ width: 18, height: 18 });
          break;
        }
      }
    }
    if (!img) return null;
    const tray = new Tray(img);
    tray.setToolTip('BioEZ');
    tray.setContextMenu(Menu.buildFromTemplate([
      { label: 'Show BioEZ', click: onShow },
      { label: 'New conversation', click: onNewChat },
      ...(onReport ? [{ label: 'Report a Bug', click: onReport }] : []),
      { type: 'separator' },
      { label: 'Quit BioEZ', click: onQuit },
    ]));
    tray.on('click', onShow);
    return tray;
  } catch {
    return null;
  }
}

module.exports = {
  clampZoom,
  readWindowState,
  attachWindowState,
  createAppTray,
  MIN_ZOOM,
  MAX_ZOOM,
};
