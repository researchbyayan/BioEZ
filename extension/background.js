// BioEZ extension. One click on the toolbar button opens the BioEZ side panel and sends a screenshot of the
// visible page to the BioEZ desktop app, which answers it. The panel shows the answer as it arrives.
// Everything goes to 127.0.0.1 only. Questions asked are listed in chrome.storage.session ("thread").
const BRIDGE = 'http://127.0.0.1:47824';

chrome.runtime.onInstalled.addListener(() => {
  chrome.sidePanel.setPanelBehavior({ openPanelOnActionClick: false }).catch(() => {});
  chrome.contextMenus.create({ id: 'solve-page', title: 'Solve this page with BioEZ', contexts: ['page', 'image', 'selection'] });
  chrome.contextMenus.create({ id: 'solve-area', title: 'Select an area to solve with BioEZ', contexts: ['page', 'image', 'selection'] });
});

// The panel opens in the same click (a user gesture), then the capture runs.
const openPanel = (tab) => chrome.sidePanel.open({ windowId: tab.windowId }).catch(() => {});
chrome.action.onClicked.addListener((tab) => { openPanel(tab); solve(tab); });
chrome.contextMenus.onClicked.addListener((info, tab) => { openPanel(tab); info.menuItemId === 'solve-area' ? solveArea(tab) : solve(tab); });
chrome.commands.onCommand.addListener(async (command, tab) => {
  if (command !== 'solve-area') return;
  tab ??= (await chrome.tabs.query({ active: true, currentWindow: true }))[0];
  if (tab) { openPanel(tab); solveArea(tab); }
});

// Buttons in the panel ask for the same work.
chrome.runtime.onMessage.addListener((message, _sender, reply) => {
  if (message?.type !== 'solve') return;
  chrome.tabs.query({ active: true, lastFocusedWindow: true }).then(async ([tab]) => {
    if (!tab) return reply({ error: 'No page is open.' });
    reply(message.area ? await solveArea(tab, message.instruction) : await solve(tab, undefined, message.instruction));
  });
  return true; // reply later
});

async function badge(tabId, text, color) {
  try {
    await chrome.action.setBadgeText({ tabId, text });
    if (color) await chrome.action.setBadgeBackgroundColor({ tabId, color });
  } catch { /* the tab closed */ }
}

async function addToThread(item) {
  const { thread = [] } = await chrome.storage.session.get('thread');
  await chrome.storage.session.set({ thread: [...thread, item].slice(-20) });
}

async function send(tab, image, asked = '') {
  const { instruction: saved = '' } = await chrome.storage.sync.get('instruction');
  const instruction = asked || saved;
  const res = await fetch(`${BRIDGE}/capture`, { method: 'POST', headers: { 'content-type': 'application/json' },
    body: JSON.stringify({ image, title: tab.title || '', url: tab.url || '', instruction }) });
  const body = await res.json().catch(() => ({}));
  if (!res.ok) throw new Error(body.error || `BioEZ answered ${res.status}.`);
  return body.id;
}

async function solve(tab, image, asked = '') {
  if (!tab?.id) return { error: 'No page is open.' };
  await badge(tab.id, '…', '#6B4A8E');
  try {
    image ??= await chrome.tabs.captureVisibleTab(tab.windowId, { format: 'png' });
    const id = await send(tab, image, asked);
    await addToThread({ id, kind: 'screenshot', title: tab.title || 'This page', question: asked, image: await thumbnail(image), at: Date.now() });
    await badge(tab.id, '✓', '#7B4FB0');
    setTimeout(() => badge(tab.id, ''), 3000);
    return { id };
  } catch (error) {
    const message = error instanceof TypeError ? 'Open the BioEZ app first, then try again.'
      : /permission|Cannot access|activeTab/i.test(String(error?.message)) ? 'Click the BioEZ button in the toolbar to send this page.' : String(error?.message || error);
    await addToThread({ id: `error-${Date.now()}`, kind: 'error', title: tab.title || 'This page', error: message, at: Date.now() });
    await badge(tab.id, '!', '#B42C2C');
    setTimeout(() => badge(tab.id, ''), 4000);
    return { error: message };
  }
}

// Let the person drag a box on the page, then send only that part.
async function solveArea(tab, asked = '') {
  if (!tab?.id) return { error: 'No page is open.' };
  let rect;
  try {
    const [result] = await chrome.scripting.executeScript({ target: { tabId: tab.id }, func: pickArea });
    rect = result?.result;
  } catch {
    return { error: 'This page cannot be selected. Use Solve this page instead.' };
  }
  if (!rect) return { cancelled: true };
  await new Promise((r) => setTimeout(r, 80)); // let the overlay disappear before the capture
  try {
    const full = await chrome.tabs.captureVisibleTab(tab.windowId, { format: 'png' });
    return await solve(tab, await crop(full, rect), asked);
  } catch (error) {
    return { error: String(error?.message || error) };
  }
}

async function toDataUrl(blob) {
  const bytes = new Uint8Array(await blob.arrayBuffer());
  let binary = '';
  for (let i = 0; i < bytes.length; i += 0x8000) binary += String.fromCharCode(...bytes.subarray(i, i + 0x8000));
  return `data:${blob.type};base64,${btoa(binary)}`;
}

async function crop(dataUrl, { x, y, width, height, ratio }) {
  const bitmap = await createImageBitmap(await (await fetch(dataUrl)).blob());
  const sx = Math.max(0, Math.round(x * ratio)), sy = Math.max(0, Math.round(y * ratio));
  const sw = Math.min(bitmap.width - sx, Math.round(width * ratio)), sh = Math.min(bitmap.height - sy, Math.round(height * ratio));
  const canvas = new OffscreenCanvas(sw, sh);
  canvas.getContext('2d').drawImage(bitmap, sx, sy, sw, sh, 0, 0, sw, sh);
  return toDataUrl(await canvas.convertToBlob({ type: 'image/png' }));
}

// A small JPEG of the screenshot for the panel's thread (the full image goes only to BioEZ).
async function thumbnail(dataUrl) {
  try {
    const bitmap = await createImageBitmap(await (await fetch(dataUrl)).blob());
    const scale = Math.min(1, 480 / bitmap.width);
    const canvas = new OffscreenCanvas(Math.round(bitmap.width * scale), Math.round(bitmap.height * scale));
    canvas.getContext('2d').drawImage(bitmap, 0, 0, canvas.width, canvas.height);
    return toDataUrl(await canvas.convertToBlob({ type: 'image/jpeg', quality: 0.7 }));
  } catch { return ''; }
}

// Runs in the page: a dimmed overlay where a drag picks the area. Esc cancels.
function pickArea() {
  return new Promise((resolve) => {
    const overlay = document.createElement('div');
    const box = document.createElement('div');
    const hint = document.createElement('div');
    Object.assign(overlay.style, { position: 'fixed', inset: '0', zIndex: 2147483647, cursor: 'crosshair', background: 'rgba(14,8,18,.35)' });
    Object.assign(box.style, { position: 'fixed', border: '2px solid #C49AEF', background: 'rgba(196,154,239,.12)', display: 'none', pointerEvents: 'none' });
    Object.assign(hint.style, { position: 'fixed', top: '16px', left: '50%', transform: 'translateX(-50%)', padding: '8px 14px', borderRadius: '10px',
      background: '#1A1320', color: '#E1CDF8', border: '1px solid #6B4A8E', font: '13px -apple-system, BlinkMacSystemFont, "Segoe UI", sans-serif', pointerEvents: 'none' });
    hint.textContent = 'Drag around the question to explain. Esc cancels.';
    overlay.append(box, hint);
    document.documentElement.appendChild(overlay);
    let start = null;
    const done = (value) => { overlay.remove(); removeEventListener('keydown', key, true); resolve(value); };
    const key = (e) => { if (e.key === 'Escape') { e.preventDefault(); done(null); } };
    addEventListener('keydown', key, true);
    overlay.addEventListener('mousedown', (e) => { start = { x: e.clientX, y: e.clientY }; box.style.display = 'block'; });
    overlay.addEventListener('mousemove', (e) => {
      if (!start) return;
      Object.assign(box.style, { left: `${Math.min(start.x, e.clientX)}px`, top: `${Math.min(start.y, e.clientY)}px`,
        width: `${Math.abs(e.clientX - start.x)}px`, height: `${Math.abs(e.clientY - start.y)}px` });
    });
    overlay.addEventListener('mouseup', (e) => {
      if (!start) return;
      const rect = { x: Math.min(start.x, e.clientX), y: Math.min(start.y, e.clientY), width: Math.abs(e.clientX - start.x), height: Math.abs(e.clientY - start.y), ratio: devicePixelRatio };
      done(rect.width < 8 || rect.height < 8 ? null : rect);
    });
  });
}
