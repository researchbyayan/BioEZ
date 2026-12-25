// Local bridge for the BioEZ browser extension: one click in the browser sends a screenshot of the
// page here, and BioEZ opens it as a new question. Listens on loopback only. A request must come from
// a browser extension (Origin chrome-extension:// or moz-extension://; web pages cannot forge that), and
// the person approves each extension once in a BioEZ dialog.
const http = require('node:http');
const { randomUUID } = require('node:crypto');
const fs = require('node:fs');
const path = require('node:path');

const PORT = 47824;
const MAX_BODY = 20 * 1024 * 1024;
const EXTENSION_ORIGIN = /^(chrome-extension|moz-extension):\/\/[a-z0-9-]{8,64}$/i;

function createCaptureBridge({ app, nativeImage, dialog, getWindow, deliver, cancel }) {
  const trustFile = () => path.join(app.getPath('userData'), 'extension-trust.json');
  const readTrust = () => { try { return JSON.parse(fs.readFileSync(trustFile(), 'utf8')); } catch { return { allowed: [], denied: [] }; } };
  const writeTrust = (t) => { try { fs.writeFileSync(trustFile(), JSON.stringify(t, null, 2), { mode: 0o600 }); } catch { /* remembered for this run only */ } };
  const session = { allowed: new Set(), denied: new Set() };
  let asking = null;

  async function approve(origin) {
    const t = readTrust();
    if (t.allowed.includes(origin) || session.allowed.has(origin)) return true;
    if (t.denied.includes(origin) || session.denied.has(origin)) return false;
    if (asking) return asking.then(() => approve(origin));
    const win = getWindow();
    win?.show(); win?.focus();
    asking = dialog.showMessageBox(win, { type: 'question', title: 'Browser extension', message: 'Let the BioEZ browser extension send screenshots here?',
      detail: `${origin}\n\nWhen you click the extension, it sends a picture of the page you are on to BioEZ, which answers it in a new chat. Nothing is sent until you click it.`,
      buttons: ['Allow', 'Don’t allow'], defaultId: 0, cancelId: 1, noLink: true });
    const { response } = await asking; asking = null;
    const ok = response === 0, next = readTrust();
    (ok ? session.allowed : session.denied).add(origin);
    if (ok) next.allowed = [...new Set([...next.allowed, origin])]; else next.denied = [...new Set([...next.denied, origin])];
    writeTrust(next);
    return ok;
  }

  function toAttachment(dataUrl) {
    if (typeof dataUrl !== 'string' || !/^data:image\/(png|jpeg|webp);base64,/.test(dataUrl)) throw new Error('Send a PNG, JPEG or WebP screenshot.');
    let image = nativeImage.createFromDataURL(dataUrl);
    if (image.isEmpty()) throw new Error('That screenshot could not be read.');
    const size = image.getSize();
    if (Math.max(size.width, size.height) > 1600) image = image.resize(size.width >= size.height ? { width: 1600 } : { height: 1600 }, { quality: 'better' });
    const data = image.toPNG().toString('base64');
    if (data.length > 8_000_000) throw new Error('The screenshot is too large.');
    return { name: 'page-screenshot.png', mime: 'image/png', data, dataUrl: `data:image/png;base64,${data}` };
  }

  const server = http.createServer((req, res) => {
    const origin = String(req.headers.origin || '');
    const send = (status, body) => {
      res.writeHead(status, { 'content-type': 'application/json', ...(EXTENSION_ORIGIN.test(origin) ? { 'access-control-allow-origin': origin, vary: 'Origin' } : {}) });
      res.end(JSON.stringify(body));
    };
    // /ping only says BioEZ is open (the extension's GET carries no Origin under its host permission). Web pages
    // always send their own Origin, so they get no answer they can read.
    if (req.method === 'GET' && req.url === '/ping' && !origin) return send(200, { app: 'bioez', version: app.getVersion() });
    if (!EXTENSION_ORIGIN.test(origin)) return send(403, { error: 'Only the BioEZ browser extension can use this.' });
    if (req.method === 'OPTIONS') {
      res.writeHead(204, { 'access-control-allow-origin': origin, 'access-control-allow-methods': 'GET, POST', 'access-control-allow-headers': 'content-type', 'access-control-max-age': '600', vary: 'Origin' });
      return res.end();
    }
    if (req.method === 'GET' && req.url === '/ping') return send(200, { app: 'bioez', version: app.getVersion() });
    let url;
    try { url = new URL(req.url || '/', 'http://127.0.0.1'); } catch { return send(400, { error: 'Bad request.' }); }
    // The side panel reads the answer as it arrives. Only an extension the person already allowed may read it.
    // POST, because an extension's GET under its host permission carries no Origin to check.
    if (req.method === 'POST' && url.pathname === '/result') {
      if (!isAllowed(origin)) return send(403, { error: 'Allow the extension in BioEZ first.' });
      const id = url.searchParams.get('id') || '';
      const result = results.get(id);
      return result ? send(200, result) : send(404, { error: 'No such question.' });
    }
    if (req.method === 'POST' && url.pathname === '/cancel') {
      if (!isAllowed(origin)) return send(403, { error: 'Allow the extension in BioEZ first.' });
      cancel(url.searchParams.get('id') || '');
      return send(200, { ok: true });
    }
    if (req.method !== 'POST' || !['/capture', '/ask'].includes(url.pathname)) return send(404, { error: 'Not found.' });
    let size = 0; const chunks = [];
    req.on('data', (chunk) => { size += chunk.length; if (size > MAX_BODY) { send(413, { error: 'The screenshot is too large.' }); req.destroy(); } else chunks.push(chunk); });
    req.on('end', async () => {
      if (size > MAX_BODY) return;
      try {
        const body = JSON.parse(Buffer.concat(chunks).toString('utf8'));
        if (!(await approve(origin))) return send(403, { error: 'BioEZ did not allow this extension. Allow it in BioEZ to use it.' });
        const id = randomUUID();
        if (url.pathname === '/ask') {
          // A follow-up typed in the side panel, asked in the same BioEZ chat as an earlier answer.
          const text = String(body.text || '').trim().slice(0, 4000);
          const after = String(body.after || '');
          if (!text) throw new Error('Type a question first.');
          if (!results.has(after)) throw new Error('That chat is no longer open in BioEZ. Solve the page again.');
          remember(id, { status: 'waiting', question: text, blocks: [] });
          deliver({ id, followUp: { text, after } });
          return send(200, { ok: true, id });
        }
        const image = toAttachment(body.image);
        const page = { title: String(body.title || '').slice(0, 200), url: String(body.url || '').slice(0, 500) };
        const instruction = String(body.instruction || '').slice(0, 2000);
        remember(id, { status: 'waiting', question: '', blocks: [] });
        deliver({ id, image, page, instruction });
        send(200, { ok: true, id });
      } catch (error) { send(400, { error: error instanceof Error ? error.message : 'Bad request.' }); }
    });
  });

  // Answers kept for the side panel: the last 20 questions, in memory only.
  const results = new Map();
  function remember(id, value) {
    results.set(id, { ...results.get(id), ...value, updated: Date.now() });
    while (results.size > 20) results.delete(results.keys().next().value);
  }
  function isAllowed(origin) { return session.allowed.has(origin) || readTrust().allowed.includes(origin); }

  return {
    start() {
      server.on('error', () => { /* another copy of BioEZ holds the port; the extension reaches that one */ });
      server.listen(PORT, '127.0.0.1');
    },
    stop() { server.close(); },
    /** The chat view reports progress for an extension question: status thinking|done|error, and the answer's blocks. */
    report(id, value) { if (results.has(id)) remember(id, value); },
  };
}

module.exports = { createCaptureBridge, PORT };
