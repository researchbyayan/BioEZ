const { app, BrowserWindow, ipcMain, dialog, Menu, nativeTheme, nativeImage, Notification, safeStorage, screen, shell, Tray } = require('electron');
const { readWindowState, attachWindowState, createAppTray } = require('./shell-ux.cjs');
const whisper = require('./whisper.cjs');
const { createModelLoader } = require('./hf-assets.cjs');
const { spawn } = require('node:child_process');
const { randomBytes, createHash } = require('node:crypto');
const http = require('node:http');
const path = require('node:path');
const fs = require('node:fs/promises');
const { resolveRoute, requestBody } = require('./protocol.cjs');
const { watchBackdrop } = require('./backdrop.cjs');
const {
  createTrialClient,
  resolveTrialUrl,
  isTrialShimConfig,
  TRIAL_EXHAUSTED_MESSAGE,
} = require('./trial-client.cjs');
const publik = require('./publik.cjs');
const { setupReport, openReport } = require('./electron-report.cjs');
const { writeAtomic } = require('./atomic-write.cjs');
const {
  OPENROUTER_CALLBACK_HEADERS,
  isKnownPublikSubject,
  allowSkipSignIn,
  allowTestSignInOverride,
  allowPublikSelfTest,
  resolveCloudHistoryEndpoint,
  buildBackendEnv,
  restoreReturningPublikAccount,
  renewIdentity,
  restoreIdentity,
  resolveActiveAccountMethod,
  sendToWindow,
  safeExternalLink,
  parseCallbackUrl,
  waitForBackendReady,
  restoreAccountSession,
  fetchWithBackendTimeout,
  createFatalErrorHandler,
  createUnhandledRejectionHandler,
} = require('./main-helpers.cjs');
let window, child, baseURL, activeRequest, backendReady, accountReady = Promise.resolve(), stopping = false;
let pageLoaded = false, updaterStarted = false, publikVerified = false, publikLocked = false;
let recentRestarts = [];
const token = randomBytes(32).toString('hex');
const root = path.join(__dirname, '..');
// Intel Macs run Electron 39 (see scripts/electron-target.mjs). Let Chromium try the GPU even when it is
// blocklisted, so WebGL falls back to Apple's renderer instead of being switched off.
if (Number(process.versions.electron.split('.')[0]) < 40 && process.platform === 'darwin') app.commandLine.appendSwitch('ignore-gpu-blocklist');
if (process.env.BIOEZ_PROFILE) app.setPath('userData', path.resolve(process.env.BIOEZ_PROFILE));
const dev = !app.isPackaged && process.env.BIOEZ_DEV === '1';
// BioEZ's own backup service (cloud/history), separate from ChemEZ's. Set BIOEZ_CLOUD_HISTORY_URL to an empty value to keep everything on this computer.
const CLOUD_HISTORY_ENDPOINT = resolveCloudHistoryEndpoint(process.env, app.isPackaged);
process.env.BIOEZ_CLOUD_HISTORY_URL = CLOUD_HISTORY_ENDPOINT;
const isSkipGateActive = () => allowSkipSignIn(process.env, app.isPackaged) && !allowPublikSelfTest(process.env, app.isPackaged);
const TRIAL_BASE_URL = resolveTrialUrl(process.env, app.isPackaged);
const trialClient = createTrialClient({
  stateFile: path.join(app.getPath('userData'), 'trial-state.json'),
  baseUrl: TRIAL_BASE_URL,
});
function isTrialEnabled() {
  if (!TRIAL_BASE_URL) return false;
  if (allowTestSignInOverride(process.env, app.isPackaged)) return false;
  if (allowSkipSignIn(process.env, app.isPackaged)) return false;
  return true;
}
function getAccountSnapshot() {
  const saved = readAccount();
  const method = saved?.method;
  const expired = (method === 'google' || method === 'email') && !(googleIdentity?.expires > Date.now()) && sessionExpired;
  const activeMethod = resolveActiveAccountMethod({ savedAccount: saved, googleIdentity, openAccount, skipGate: isSkipGateActive() });
  return { saved, method, expired, activeMethod };
}
function isGuestTrialActive() {
  if (!isTrialEnabled()) return false;
  const { activeMethod, expired } = getAccountSnapshot();
  return !activeMethod && !expired;
}
function stripTrialShimConfig(state) {
  if (state && isTrialShimConfig(state.config)) {
    return { ...state, config: null, has_key: false, ready: false };
  }
  return state;
}
async function launchBackend() {
  const executable = app.isPackaged
    ? path.join(process.resourcesPath, 'backend', process.platform === 'win32' ? 'bioez-backend.exe' : 'bioez-backend')
    : process.env.BIOEZ_PYTHON || path.join(root, '.venv', process.platform === 'win32' ? 'Scripts/python.exe' : 'bin/python');
  const service = child = spawn(executable, app.isPackaged ? [] : [path.join(root, 'backend', 'run.py')], {
    env: buildBackendEnv(process.env, {
      isPackaged: app.isPackaged,
      token,
      dataDir: app.getPath('userData'),
      cloudHistoryEndpoint: CLOUD_HISTORY_ENDPOINT,
    }),
    stdio: ['ignore', 'pipe', 'pipe'], windowsHide: true,
  });
  let ready = false;
  // Backend diagnostics go to stderr; do not forward user data to logs.
  service.stderr.on('data', () => {});
  service.on('exit', () => {
    if (!ready || stopping || service !== child) return;
    activeRequest?.abort();
    baseURL = undefined;
    recentRestarts = recentRestarts.filter(time => Date.now() - time < 60000);
    if (recentRestarts.length < 2) {
      recentRestarts.push(Date.now());
      backendReady = startBackend().then(() => restoreAccountSession(openAccount, {
        openHistory: (subject, cloudToken) => openHistory(subject, cloudToken, fetchBackend),
        startBackup: () => startBackup(fetchBackend),
      }));
      backendReady
        .then(() => sendToWindow(window, 'bioez:event', { type: 'error', message: 'The local biology service restarted after a failure. Your saved chats are safe. Retry the question; session-only API keys may need reconnecting.' }))
        .catch(() => sendToWindow(window, 'bioez:event', { type: 'error', message: 'The local biology service could not restart. Reopen BioEZ to reconnect; your saved chats are safe.' }));
    } else {
      backendReady = Promise.reject(new Error('The biology service stopped repeatedly. Reopen BioEZ to reconnect.'));
      backendReady.catch(() => {});
      sendToWindow(window, 'bioez:event', { type: 'error', message: 'The biology service stopped repeatedly. Reopen BioEZ to reconnect; your saved chats are safe.' });
    }
  });
  const result = await waitForBackendReady({
    stdout: service.stdout,
    service,
    timeoutMs: 60_000,
    isCurrent: () => service === child,
    onTimeout: () => {
      if (child === service) {
        child = null;
        baseURL = undefined;
      }
    },
  });
  baseURL = result.url;
  ready = true;
  return result;
}
async function startBackend() {
  // run.py calls sock.listen(128) before emitting {"ready":true,"port":...} on stdout,
  // so the kernel socket accepts requests immediately without 100ms /health polling.
  await launchBackend();
}
function fetchBackend(method, route, body, signal) {
  return fetchWithBackendTimeout({ url: baseURL + route, method, token, body, signal });
}
async function callBackend(method, route, body, signal) {
  await backendReady;
  // Startup readiness line is emitted just before uvicorn enters its loop.
  return fetchBackend(method, route, body, signal);
}
function trusted(event) {
  if (!window || event.sender !== window.webContents || event.senderFrame !== window.webContents.mainFrame) throw new Error('Untrusted IPC sender.');
}
// Browser extension questions are answered here in the background: the BioEZ window does not move or change,
// and the extension's side panel shows the answer as it streams. The chat is saved in BioEZ's history too.
const captureChats=new Map(); // extension question id -> BioEZ conversation id
const extensionRequests=new Map();
async function answerForExtension({id,image,page,instruction,followUp}) {
  const report=(value)=>captureBridge.report(id,value);
  const conversation=followUp?captureChats.get(followUp.after)??null:null;
  if(followUp&&!conversation)return report({status:'error',blocks:[],error:'That chat is no longer open in BioEZ. Solve the page again.'});
  const where=page?.title?` The page is titled "${page.title}".`:'';
  const text=followUp?followUp.text:(instruction?.trim()||'You are a patient biology tutor. This screenshot shows a page with biology questions. Find each question on it, answer it, and explain why that answer is right (and, for multiple choice, why the other options are wrong) in plain language. Name the key biological idea each question tests, and use a diagram only where it makes the explanation clearer.')+where;
  const state={status:'thinking',message:'Reading the page…',draft:'',blocks:[],follow_ups:[]};
  report(state);
  try{
    await backendReady;
    // A new question replaces one still running, so a slow answer never blocks the next.
    for(const [other,controller] of extensionRequests)if(other!==id)controller.abort();
    const controller=new AbortController();extensionRequests.set(id,controller);
    const body={text,images:image?[{name:image.name,mime:image.mime,data:image.data}]:[],conversation_id:conversation,response_style:'balanced',level:'undergraduate',command:null};
    let response;
    for(let attempt=0;;attempt++){
      try{response=await callBackend('POST','/chat',body,controller.signal);break;}
      catch(error){
        // The stopped answer takes a moment to let go; wait for it rather than failing.
        if(controller.signal.aborted||attempt>=20||!/already being generated/.test(String(error?.message)))throw error;
        if(attempt===0){state.message='Finishing the earlier answer first…';report({...state});}
        await new Promise(r=>setTimeout(r,500));
      }
    }
    let buffer='';const decoder=new TextDecoder();
    const handle=(event)=>{
      if(event.type==='start'&&event.conversation_id)captureChats.set(id,event.conversation_id);
      else if(event.type==='status')state.message=event.message||state.message;
      else if(event.type==='draft'&&event.text)state.draft=event.text;
      else if(event.type==='draft_delta'&&event.delta)state.draft+=event.delta;
      else if(event.type==='block'&&event.block){state.blocks=[...state.blocks,event.block];state.draft='';}
      else if(event.type==='done'&&event.follow_ups)state.follow_ups=event.follow_ups.slice(0,3);
      else if(event.type==='error')throw new Error(event.message||'BioEZ could not answer.');
      report({...state});
    };
    for await (const chunk of response.body){
      buffer+=decoder.decode(chunk,{stream:true});
      if(buffer.length>16_000_000)throw new Error('The answer was too large to show.');
      let newline;
      while((newline=buffer.indexOf('\n'))!==-1){const line=buffer.slice(0,newline);buffer=buffer.slice(newline+1);if(line.trim())handle(JSON.parse(line));}
    }
    if(captureChats.has(id)&&conversation)captureChats.set(id,conversation);
    const failed=state.blocks.length===0||state.blocks.every(block=>block.type==='error');
    report({...state,status:failed?'error':'done',error:failed?(state.blocks.map(b=>b.text).filter(Boolean).join(' ')||'BioEZ could not answer.'):undefined});
    if(window&&!window.isDestroyed())window.webContents.send('bioez:history-changed');
  }catch(error){
    const stopped=extensionRequests.get(id)?.signal.aborted;
    report({...state,status:'error',error:stopped?'Stopped.':error instanceof Error?error.message:String(error)});
  }finally{extensionRequests.delete(id);}
}
const captureBridge=require('./capture-bridge.cjs').createCaptureBridge({app,nativeImage,dialog,getWindow:()=>window&&!window.isDestroyed()?window:null,
  deliver:(capture)=>{void answerForExtension(capture);},
  cancel:(id)=>extensionRequests.get(id)?.abort()});
const STUDY_WRITE_COMMANDS = new Set([
  'tutorStart', 'tutorReply', 'tutorAction',
  'createFlashcard', 'generateFlashcards', 'reviewFlashcard', 'deleteFlashcard',
  'generateQuiz', 'gradeQuizQuestion', 'completeQuiz', 'deleteQuiz',
  'recordQuizResult', 'clearMastery',
]);
const EMPTY_MASTERY = {
  overall: { mastery: 0, tier: 'just_started', tier_label: 'Just started', topics_count: 0, mastered_count: 0, attempts: 0, total_questions: 0, total_correct: 0, accuracy: 0, last_practiced: null },
  topics: [],
  recent: [],
};
function isAccountSessionExpired() {
  // Without an identity the backend is on the shared local store. A token that lapses mid-session is different:
  // the backend is still on this account's own store, so its chats and study data stay readable.
  const saved = readAccount();
  if (!saved) return false;
  if (['google', 'email'].includes(saved.method)) return !googleIdentity;
  if (saved.method === 'publik' && !isSkipGateActive()) return !isKnownPublikSubject(openAccount?.subject);
  return false;
}
const TRIAL_DISALLOWED_COMMANDS = new Set([
  'saveConfig', 'saveVisionConfig', 'deleteKey', 'deleteCredentials', 'deleteVisionConfig',
  'testConnection', 'testVisionConnection', 'loadModels',
  'tutorStart', 'tutorReply', 'tutorAction', 'generateFlashcards', 'generateQuiz',
]);
ipcMain.handle('bioez:request', async (event, command, payload) => {
  trusted(event);
  await accountReady;
  if (isGuestTrialActive()) {
    if (command === 'getConfig') {
      return { config: { provider: 'compatible', endpoint: '', model: 'Free Trial' }, has_key: true, ready: true, image_support: 'supported', warning: '' };
    }
    if (command === 'suggestQuestion') return { question: '' };
    if (TRIAL_DISALLOWED_COMMANDS.has(command)) {
      throw new Error('Sign in to connect your own AI service.');
    }
  }
  const [method, route] = resolveRoute(command,payload);
  const expired = isAccountSessionExpired();
  if (expired) {
    if (['listConversations','searchConversations','tutorList'].includes(command)) return [];
    if (command === 'listFlashcards') return {cards:[], due_count:0, total_count:0, topics:[]};
    if (command === 'listQuizzes') return {quizzes:[]};
    if (command === 'getMastery') return EMPTY_MASTERY;
    if (STUDY_WRITE_COMMANDS.has(command)) throw new Error('Your session expired. Sign in again to save study progress.');
  }
  const body = requestBody(command, payload);
  const data = await (await callBackend(method, route, body)).json();
  return command === 'getConfig' ? stripTrialShimConfig(data) : data;
});
ipcMain.handle('bioez:chat', async (event,payload) => {
  trusted(event);
  await accountReady;
  if (activeRequest) throw new Error('An answer is already in progress.');
  const keptCommands = ['versus','stepbystep','practice','calc'];
  const legacyCommands = ['synthesis','nomenclature','lab','spectra'];
  if (payload?.command != null) {
    if (legacyCommands.includes(payload.command)) payload = {...payload, command: null};
    else if (!keptCommands.includes(payload.command)) throw new Error('Invalid selected command.');
  }
  if (payload?.response_style === 'mechanism') payload = {...payload, response_style: 'balanced'};
  if (payload?.response_style !== undefined && !['balanced','concise'].includes(payload.response_style)) throw new Error('Invalid answer style.');
  if (payload?.level !== undefined && !['school','undergraduate','graduate'].includes(payload.level)) throw new Error('Invalid learner level.');
  if (!payload || typeof payload.text !== 'string' || (!payload.text.trim() && !payload.images?.length) || payload.text.length > 12000 || !Array.isArray(payload.images) || payload.images.length > 4 || payload.images.some(image=>!image||image.mime!=='image/png'||typeof image.data!=='string'||image.data.length>8_000_000)) throw new Error('Enter a question or attach up to four supported images.');
  const inTrial = isGuestTrialActive();
  if (inTrial && trialClient.left() <= 0) {
    throw new Error(TRIAL_EXHAUSTED_MESSAGE);
  }
  activeRequest = new AbortController();
  const send = value => { if (window && !window.isDestroyed()) window.webContents.send('bioez:event',value); };
  let hadError = false;
  let restoreConfig = null;
  let configuredShim = false;
  try {
    if (inTrial) {
      trialClient.markStarted();
      trialClient.takeLastError();
      const prevState = await (await callBackend('GET', '/config')).json().catch(() => null);
      if (prevState?.config && !isTrialShimConfig(prevState.config)) {
        restoreConfig = prevState.config;
      }
      const shim = await trialClient.ensureServer();
      await callBackend('PUT', '/config', {
        provider: 'compatible',
        endpoint: shim.baseUrl,
        model: 'Free Trial',
        api_key: shim.apiKey,
      });
      configuredShim = true;
    }
    const response = await callBackend('POST','/chat',payload,activeRequest.signal);
    let buffer = '';
    const decoder = new TextDecoder();
    for await (const chunk of response.body) {
      buffer += decoder.decode(chunk,{stream:true});
      if (buffer.length > 16_000_000) throw new Error('The answer diagram exceeded the display limit. Ask for fewer structures.');
      let newline;
      while ((newline = buffer.indexOf('\n')) !== -1) {
        const line = buffer.slice(0,newline); buffer = buffer.slice(newline+1);
        if (line.trim()) {
          const parsed = JSON.parse(line);
          if (parsed?.type === 'error') hadError = true;
          if (inTrial && parsed?.type === 'block' && parsed.block?.type === 'error') {
            const trialError = trialClient.takeLastError();
            if (trialError) {
              parsed.block = { ...parsed.block, text: trialError };
            } else if (/insufficient balance/i.test(parsed.block.text || '')) {
              parsed.block = { ...parsed.block, text: TRIAL_EXHAUSTED_MESSAGE };
            }
          }
          send(parsed);
        }
      }
    }
  } catch (error) {
    hadError = true;
    if (error.name !== 'AbortError') send({type:'error',message:error.message});
  } finally {
    const aborted = !!activeRequest?.signal?.aborted;
    if (configuredShim) {
      await callBackend('DELETE', '/credentials').catch(() => {});
      const nextConfig = restoreConfig
        ? {
            provider: restoreConfig.provider,
            model: restoreConfig.model,
            endpoint: restoreConfig.endpoint ?? '',
            auth_mode: restoreConfig.auth_mode ?? 'api_key',
            fallbacks: Array.isArray(restoreConfig.fallbacks) ? restoreConfig.fallbacks : [],
          }
        : { provider: 'gemini', endpoint: '', model: 'gemini-3.5-flash-lite' };
      await callBackend('PUT', '/config', nextConfig).catch(() => {});
    }
    activeRequest = null;
    send({type:'finished'});
    // A finished answer while BioEZ is in the background gets a system notification.
    if (!hadError && !aborted && window && !window.isDestroyed() && (!window.isFocused() || !window.isVisible())) {
      try {
        if (Notification.isSupported()) {
          const note = new Notification({ title: 'BioEZ', body: 'Your biology answer is ready.' });
          note.on('click', () => focusApp('show'));
          note.show();
        }
      } catch {}
    }
  }
});
// Links the app may open in the user's browser: email, and https on these sites only.
const LINK_HOSTS = ['github.com','linkedin.com','www.linkedin.com','scholar.google.com','openrouter.ai','build.nvidia.com','aistudio.google.com','platform.openai.com','console.anthropic.com'];
const releaseInfo=require('./release-info.cjs').createReleaseInfo({app,root});
const { getDeviceInfo } = require('./device-info.cjs');
ipcMain.handle('bioez:app-info',event=>{trusted(event);return releaseInfo.appInfo();});
ipcMain.handle('bioez:device-info',event=>{trusted(event);return getDeviceInfo();});
ipcMain.handle('bioez:credits',event=>{trusted(event);return releaseInfo.credits();});
ipcMain.handle('bioez:license',(event,id)=>{trusted(event);return releaseInfo.license(id);});
ipcMain.handle('bioez:credit-source',async(event,id)=>{trusted(event);return shell.openExternal(await releaseInfo.source(id));});
ipcMain.handle('bioez:updates',event=>{trusted(event);return releaseInfo.updates();});
const updater=require('./updater.cjs').createUpdater({app,shell,releaseInfo,send:value=>pageLoaded&&sendToWindow(window,'bioez:update',value)});
ipcMain.handle('bioez:update-download',event=>{trusted(event);return updater.download();});
ipcMain.handle('bioez:update-install',event=>{trusted(event);updater.install();});
ipcMain.handle('bioez:open-reference', (event, url) => {
  trusted(event);
  if(typeof url!=='string'||url.length>2000)return false;
  try {
    const target=new URL(url),host=target.hostname;
    if(target.protocol!=='https:'||target.username||target.password||!host.includes('.')||/^[\d.:\[\]]+$/.test(host)||host.endsWith('.local')||host.endsWith('.localhost'))return false;
    return shell.openExternal(target.href).then(()=>true);
  } catch {return false;}
});
ipcMain.handle('bioez:open-link', (event, url) => {
  trusted(event);
  const href = safeExternalLink(url, LINK_HOSTS);
  if (href) return shell.openExternal(href).then(() => true);
  return false;
});
// Sign in with OpenRouter (OAuth PKCE): the browser approves, a one-off localhost listener
// receives the code, and the key goes straight from OpenRouter into BioEZ's key store.
ipcMain.handle('bioez:openrouter-signin', async event => {
  trusted(event);
  const verifier = randomBytes(32).toString('base64url');
  const challenge = createHash('sha256').update(verifier).digest('base64url');
  const state = randomBytes(16).toString('hex');
  const returnStyles = await fs.readFile(path.join(root,'dist/auth/return.css'),'utf8');
  const code = await new Promise((resolve, reject) => {
    let settled = false;
    const finish = (err, value) => {
      if (settled) return;
      settled = true;
      clearTimeout(timer);
      try { server.close(); } catch {}
      if (err) reject(err); else resolve(value);
    };
    const server = http.createServer((request, response) => {
      for (const [header, value] of Object.entries(OPENROUTER_CALLBACK_HEADERS)) response.setHeader(header, value);
      const url = parseCallbackUrl(request.url);
      if (!url) { response.writeHead(400).end(); return; }
      if (url.pathname !== '/callback') { response.writeHead(404).end(); return; }
      const ok = url.searchParams.get('state') === state && url.searchParams.get('code');
      response.writeHead(200, {'Content-Type':'text/html; charset=utf-8'}).end(`<!doctype html><title>${ok ? 'Signed In' : 'Sign-In Failed'} | BioEZ</title><meta name="viewport" content="width=device-width, initial-scale=1"><style>${returnStyles}</style><body><main><h1>${ok ? 'Signed In' : 'Sign-In Failed'}</h1><p>${ok ? 'You can close this tab and return to BioEZ.' : 'Return to BioEZ and try again.'}</p></main>`);
      if (ok) finish(null, url.searchParams.get('code'));
      else finish(new Error('OpenRouter sign-in was cancelled or did not match this request.'));
    });
    const timer = setTimeout(() => finish(new Error('OpenRouter sign-in timed out after 5 minutes.')), 300000);
    server.on('error', () => finish(new Error('Could not start the local sign-in callback server. Try again.')));
    server.listen(0, '127.0.0.1', () => {
      const address = server.address();
      if (!address || typeof address === 'string') {
        finish(new Error('Could not start the local sign-in callback server. Try again.'));
        return;
      }
      const callback = `http://localhost:${address.port}/callback`;
      const auth = new URL('https://openrouter.ai/auth');
      auth.search = new URLSearchParams({callback_url:callback, code_challenge:challenge, code_challenge_method:'S256', state}).toString();
      shell.openExternal(auth.href).catch(err => finish(err instanceof Error ? err : new Error('Could not open the browser for OpenRouter sign-in.')));
    });
  });
  const exchange = await fetch('https://openrouter.ai/api/v1/auth/keys', {
    method:'POST',
    headers:{'Content-Type':'application/json'},
    body:JSON.stringify({code, code_verifier:verifier, code_challenge_method:'S256'}),
    signal:AbortSignal.timeout(15000),
  });
  const data = await exchange.json().catch(() => ({}));
  if (!exchange.ok || typeof data.key !== 'string') throw new Error('OpenRouter did not issue a key. Try signing in again.');
  await callBackend('PUT', '/config', {provider:'compatible', endpoint:'https://openrouter.ai/api/v1', model:'auto', api_key:data.key});
  return (await callBackend('GET', '/config')).json();
});
ipcMain.handle('bioez:cancel', event => { trusted(event); activeRequest?.abort(); });
ipcMain.handle('bioez:appearance', event => {trusted(event);return {reducedTransparency:nativeTheme.prefersReducedTransparency};});
ipcMain.handle('bioez:publik-plan', async (event) => {
  trusted(event);
  if (!publikVerified || publikLocked) throw new Error('Sign in with Publik first.');
  const {choice}=await publik.offerPlan(publikUI);
  return {choice};
});
// The publik card in Model & API: usage as a percentage only (never money), and the user's choice.
ipcMain.handle('bioez:publik-status', async (event) => {
  trusted(event);
  await accountReady;
  const c=publik.readCredential();
  const status={base_url:c?.base_url||publik.DEFAULT_BASE_URL,choice:c?.choice??null,signed_in:false,used_percent:null,plan:null};
  if(!c?.key)return status;
  try{
    const {status:httpStatus,wallet}=await publik.readWallet(c.key);
    if(wallet&&wallet.claim_state==='claimed'){
      // Online again after an offline start, or just signed in: Publik works without a restart.
      publikVerified=true;publikLocked=false;status.signed_in=true;
      status.used_percent=typeof wallet.used_percent==='number'?wallet.used_percent:typeof wallet.prepaid_remaining_percent==='number'?100-wallet.prepaid_remaining_percent:null;
      status.plan=wallet.plan?.label??null;
    }else if(wallet||httpStatus===401){
      publikVerified=false;publikLocked=true;
    }
  }catch{
    status.signed_in=publikVerified&&!publikLocked;
  }
  return status;
});
// Stop using publik keeps the install key; the stored choice stops the start-up step reconnecting it.
ipcMain.handle('bioez:publik-use', async (event, use) => {
  trusted(event);
  if (use && (!publikVerified || publikLocked)) throw new Error('Sign in with Publik before using Publik AI.');
  publik.setChoice(use?'publik':'own_key');
  if(use){const provider=publik.resolveProvider(null);if(provider.kind==='publik')await callBackend('PUT','/config',{provider:'compatible',endpoint:provider.baseURL,model:publik.MODELS.balanced,api_key:provider.apiKey});}
  else await callBackend('DELETE','/credentials');
  return (await callBackend('GET','/config')).json();
});
ipcMain.handle('bioez:window', (event, action) => {
  trusted(event);
  if (!window || window.isDestroyed()) return false;
  if (!['minimize','toggle-maximize','toggle-fullscreen','close','repaint'].includes(action)) throw new Error('Invalid window action.');
  // The transparent window can keep stale pixels where content disappeared (e.g. the welcome
  // screen behind a new chat), especially with GPU compositing off; repaint the whole page.
  if (action === 'repaint') window.webContents.invalidate();
  else if (action === 'minimize') window.minimize();
  else if (action === 'toggle-fullscreen') window.setFullScreen(!window.isFullScreen());
  else if (action === 'toggle-maximize') { if(window.isFullScreen()) window.setFullScreen(false); else window.isMaximized() ? window.unmaximize() : window.maximize(); }
  else window.close();
  return true;
});
ipcMain.handle('bioez:pick-image', async event => {
  trusted(event);
  const result = await dialog.showOpenDialog(window,{properties:['openFile'],filters:[{name:'Images',extensions:['png','jpg','jpeg','webp']}]});
  if (result.canceled || !result.filePaths[0]) return null;
  const filePath = result.filePaths[0];
  const info = await fs.stat(filePath);
  if (info.size > 15 * 1024 * 1024) throw new Error('Choose an image smaller than 15 MB.');
  const {imageDimensions} = await import('../shared/image-input.mjs');
  imageDimensions(await fs.readFile(filePath));
  let image = nativeImage.createFromPath(filePath);
  if (image.isEmpty()) throw new Error('That file is not a readable PNG, JPEG, or WebP image.');
  const size = image.getSize();
  if (Math.max(size.width,size.height) > 1600) image = image.resize(size.width >= size.height ? {width:1600} : {height:1600},{quality:'better'});
  const data = image.toPNG().toString('base64');
  if (data.length > 8_000_000) throw new Error('The processed image is too large. Try a smaller image.');
  return {name:path.basename(filePath),mime:'image/png',data,dataUrl:`data:image/png;base64,${data}`};
});
ipcMain.handle('bioez:save-image', async (event, payload) => {
  trusted(event);
  if (!payload || !['svg','png'].includes(payload.format) || typeof payload.data !== 'string' || payload.data.length > 12000000) throw new Error('Invalid image export.');
  const {canceled,filePath} = await dialog.showSaveDialog(window,{defaultPath:`bioez-diagram.${payload.format}`,filters:[{name:payload.format.toUpperCase(),extensions:[payload.format]}]});
  if (canceled || !filePath) return false;
  await fs.writeFile(filePath,payload.format === 'svg' ? payload.data : Buffer.from(payload.data,'base64'));
  return true;
});
ipcMain.handle('bioez:save-text', async (event, text) => {
  trusted(event);
  if (typeof text !== 'string' || text.length > 10_000_000) throw new Error('Invalid conversation export.');
  const {canceled,filePath} = await dialog.showSaveDialog(window,{defaultPath:'bioez-conversation.md',filters:[{name:'Markdown',extensions:['md']}]});
  if (canceled || !filePath) return false;
  await fs.writeFile(filePath,text,'utf8');
  return true;
});
let windowStateController;
let appTray;
function focusApp(mode) {
  if (!window || window.isDestroyed()) {
    createWindow();
    loadApp();
    return;
  }
  if (window.isMinimized()) window.restore();
  window.show();
  window.focus();
  if (mode === 'new-chat') window.webContents.send('bioez:shell-action', 'new-chat');
}
ipcMain.handle('bioez:zoom', (event, action) => {
  trusted(event);
  if (!windowStateController) return 1;
  const current = windowStateController.getZoom();
  if (action === 'in') return windowStateController.setZoom(current + 0.1);
  if (action === 'out') return windowStateController.setZoom(current - 0.1);
  if (action === 'reset') return windowStateController.setZoom(1);
  return current;
});
const hfManifestPath = path.join(root, 'shared', 'hf-assets-manifest.json');
const repoModelsDir = path.join(root, 'frontend', 'src', 'diagrams', 'models');
const dictation = whisper.createDictation({
  userDataDir: app.getPath('userData'),
  resourcesPath: process.resourcesPath,
  manifestPath: hfManifestPath,
  sendStatus: value => sendToWindow(window, 'bioez:whisper-status-event', value),
});
const modelLoader = createModelLoader({
  userDataDir: app.getPath('userData'),
  repoModelsDir,
  isPackaged: app.isPackaged,
  manifestPath: hfManifestPath,
  sendStatus: value => sendToWindow(window, 'bioez:model-status', value),
});
ipcMain.handle('bioez:whisper-status', (event) => {
  trusted(event);
  return dictation.status();
});
ipcMain.handle('bioez:whisper-download', (event) => {
  trusted(event);
  return dictation.download();
});
ipcMain.handle('bioez:whisper-cancel', (event) => {
  trusted(event);
  return dictation.cancel();
});
ipcMain.handle('bioez:transcribe', async (event, wavBase64) => {
  trusted(event);
  const text = await dictation.transcribe(wavBase64);
  return { text };
});
ipcMain.handle('bioez:load-model', (event, id) => {
  trusted(event);
  return modelLoader.load(id);
});
ipcMain.handle('bioez:cancel-model', (event, id) => {
  trusted(event);
  return modelLoader.cancel(id);
});
function createWindow() {
  pageLoaded = false;
  const area = screen.getPrimaryDisplay().workAreaSize;
  const stateFile = path.join(app.getPath('userData'), 'window-state.json');
  const saved = readWindowState(stateFile, screen.getAllDisplays(), area);
  // Keep the main window strictly opaque with a theme-matched dark surface so macOS
  // WindowServer and Windows DWM never blend a full-window transparent layer every frame.
  window = new BrowserWindow({
    ...(saved.x !== undefined && saved.y !== undefined ? { x: saved.x, y: saved.y } : {}),
    width: saved.width, height: saved.height, minWidth: 840, minHeight: 620,
    show: false,
    transparent: false,
    frame: process.platform === 'darwin',
    ...(process.platform === 'darwin' ? { titleBarStyle: 'hidden', trafficLightPosition: { x: 20, y: 20 }, zoomToPageWidth: false } : {}),
    backgroundColor: '#100c14',
    title: 'BioEZ',
    webPreferences: { preload: path.join(__dirname, 'preload.cjs'), contextIsolation: true, nodeIntegration: false, sandbox: true },
  });
  let shown = false;
  const reveal = () => {
    if (shown || !window || window.isDestroyed()) return;
    shown = true;
    clearTimeout(revealTimer);
    if (saved.maximized) window.maximize();
    window.show();
  };
  const revealTimer = setTimeout(reveal, 1500);
  revealTimer.unref?.();
  window.once('ready-to-show', reveal);
  windowStateController = attachWindowState(window, stateFile, screen);
  windowStateController.initZoom(saved.zoom);
  window.webContents.on('did-start-loading', () => { pageLoaded = false; });
  window.webContents.on('did-finish-load', () => {
    pageLoaded = true;
    if (window && !window.isDestroyed()) window.webContents.setZoomFactor(windowStateController.getZoom());
    if (!updaterStarted) {
      updaterStarted = true;
      updater.start();
    }
  });
  window.on('closed', () => { clearTimeout(revealTimer); pageLoaded = false; });
  window.webContents.setWindowOpenHandler(() => ({ action: 'deny' }));
  watchBackdrop(window, value => { sendToWindow(window, 'bioez:backdrop', value); });
  let lastRendererRecovery = 0;
  window.webContents.on('render-process-gone', (_event, details) => {
    if (stopping || details.reason === 'clean-exit') return;
    activeRequest?.abort();
    if (Date.now() - lastRendererRecovery > 60000) {
      lastRendererRecovery = Date.now();
      setTimeout(() => { if (window && !window.isDestroyed()) window.reload(); }, 300);
    } else {
      dialog.showErrorBox('The chat view stopped', 'Your saved chats are safe. Reopen BioEZ to reload the chat view.');
    }
  });
  window.webContents.on('will-navigate', (event, url) => { if (url !== window.webContents.getURL()) event.preventDefault(); });
}
function loadApp() {
  if (!window || window.isDestroyed()) return;
  const load = dev ? window.loadURL('http://127.0.0.1:5174') : window.loadFile(path.join(root,'dist','index.html'));
  load.catch(() => {});
}
// Sign in with publik: its screens are message boxes on the main window, and the sign-in is a modal child
// window with an in-memory session. The app's own screens load only after the gate.
function publikSignInWindow(parent, embedUrl) {
  const parsedEmbed = publik.parsePublikEmbedUrl(embedUrl);
  if (!parsedEmbed || !parent || parent.isDestroyed()) return Promise.resolve('closed');
  const expectedOrigin = parsedEmbed.origin;
  return new Promise((resolve) => {
    const win = new BrowserWindow({parent,modal:true,width:480,height:720,title:'Sign in with publik',
      webPreferences:{partition:'publik-embed',sandbox:true,contextIsolation:true,nodeIntegration:false}});
    let result='closed';
    const closeSafely=()=>{if(!win.isDestroyed())win.close();};
    const watch=(url)=>{
      if(result==='done'||!publik.isPublikDoneUrl(url,expectedOrigin))return;
      result='done';
      if(!win.isDestroyed()&&win.webContents.isLoading())win.webContents.once('did-finish-load',closeSafely);else closeSafely();
    };
    win.webContents.setWindowOpenHandler(()=>({action:'deny'}));
    const guardNav=(event,url)=>{if(!publik.isAllowedPublikNav(url??event.url,expectedOrigin))event.preventDefault();};
    win.webContents.on('will-navigate',guardNav);
    win.webContents.on('will-redirect',guardNav);
    win.webContents.on('did-navigate',(_event,url)=>watch(url));
    win.webContents.on('did-navigate-in-page',(_event,url,isMainFrame)=>{if(isMainFrame)watch(url);});
    win.on('closed',()=>resolve(result));
    win.loadURL(parsedEmbed.href).catch(()=>{closeSafely();});
  });
}
const publikUI={
  show:async(s,signal)=>{
    if(!window||window.isDestroyed())return s.cancelAction??'cancel';
    const cancelId=s.cancelAction?s.buttons.findIndex(b=>b.action===s.cancelAction):-1;
    const options={title:s.title,message:s.title,detail:[s.body,s.note].filter(Boolean).join('\n\n'),buttons:s.buttons.map(b=>b.label),defaultId:0,noLink:true,signal};
    if(cancelId>=0)options.cancelId=cancelId;
    const {response}=await dialog.showMessageBox(window,options);
    return s.buttons[response]?.action??s.cancelAction??'cancel';
  },
  signIn:(embedUrl)=>!window||window.isDestroyed()?Promise.resolve('closed'):publikSignInWindow(window,embedUrl),
};
// When the person has no model set up yet and publik is their choice, connect publik's OpenAI-compatible API.
// Publik accounts answer with Publik; Google and email accounts use the person's own service. Saved keys are kept.
async function matchServiceToSignIn(method) {
  const {config}=await (await callBackend('GET','/config')).json();
  let onPublik=false;try{onPublik=new URL(config.endpoint).hostname.endsWith('publikhq.com');}catch{}
  const onTrialShim=isTrialShimConfig(config);
  if(method!=='publik'){
    if(onPublik||onTrialShim){
      if(onPublik)publik.setChoice('own_key');
      await callBackend('DELETE','/credentials');
      if(onTrialShim)await callBackend('PUT','/config',{provider:'gemini',endpoint:'',model:'gemini-3.5-flash-lite'});
    }
    return;
  }
  publik.setChoice('publik');
  const provider=publik.resolveProvider(null);
  if(provider.kind!=='publik')return;
  await callBackend('PUT','/config',{provider:'compatible',endpoint:provider.baseURL,model:onPublik?config.model:publik.MODELS.balanced,api_key:provider.apiKey});
}
// Sign-in: the first screen offers Google (then the person's own key) or publik (then no key).
// Only the chosen method is kept on this computer; Google and email sign-in use the service shared with ChemEZ (google-auth.cjs).
const accountFile=()=>path.join(app.getPath('userData'),'account.json');
// One profile per account, so the next person to sign in never inherits a name, level or age check.
const accountKey=()=>{const subject=readAccount()?.subject;return typeof subject==='string'&&subject?createHash('sha256').update(subject).digest('hex').slice(0,16):'';};
const profileFile=()=>{const key=accountKey();return path.join(app.getPath('userData'),key?`profile-${key}.json`:'profile.json');};
function readProfile(){try{const value=JSON.parse(require('node:fs').readFileSync(profileFile(),'utf8'));return value&&typeof value.name==='string'&&Number.isInteger(value.birth_year)&&value.consent_version?value:null;}catch{return null;}}
function readAccount(){try{const value=JSON.parse(require('node:fs').readFileSync(accountFile(),'utf8'));return ['google','email','publik'].includes(value?.method)?value:null;}catch{return null;}}
async function writeAccount(value){
  await writeAtomic(accountFile(),JSON.stringify(value));
  // The profile saved before accounts were separate goes to the first account, like its chats.
  if(accountKey()&&!require('node:fs').existsSync(profileFile()))await fs.rename(path.join(app.getPath('userData'),'profile.json'),profileFile()).catch(()=>{});
  // Only now does readProfile() answer for this account, so its own policy choice decides about the backup.
  await startBackup();
}
// False only when a build is pointed at an invalid sign-in address; the sign-in screen then says so.
const GOOGLE_READY=require('./google-auth.cjs').configured();
let googleIdentity;
// The first policy that describes the backup. Nothing is uploaded for anyone who has not accepted it.
const BACKUP_POLICY='2026-12-23';
const backupAccepted=()=>(readProfile()?.consent_version||'')>=BACKUP_POLICY;
// Sign-in tokens last 15 minutes. This computer trades one for its own, which signing out ends.
async function registerComputer(identity){
  if(!CLOUD_HISTORY_ENDPOINT)return identity;
  try{
    const res=await fetch(CLOUD_HISTORY_ENDPOINT+'/session',{method:'POST',headers:{'Authorization':'Bearer '+identity.token,'Cache-Control':'no-store'},signal:AbortSignal.timeout(12000)});
    if(!res.ok)return identity;
    const {token,expires}=await res.json();
    return typeof token==='string'&&Number.isFinite(expires)?{...identity,token,expires,backup:true}:identity;
  }catch{return identity;}
}
const renewal={refresh:cookie=>require('./google-auth.cjs').refreshSession(cookie),register:registerComputer};
// Until this computer has its own token, keep the short one alive and keep asking for the long one.
let renewTimer;
function scheduleRenewal(delay){
  clearTimeout(renewTimer);
  const identity=googleIdentity;
  if(!identity?.cookie||identity.backup)return;
  renewTimer=setTimeout(async()=>{
    try{
      const next=await renewIdentity(identity,renewal);
      if(googleIdentity!==identity)return;
      googleIdentity=next;
      await writeSession(next);
      if(next.backup&&openAccount?.subject===next.subject){openAccount.cloudToken=next.token;await startBackup();}
      scheduleRenewal();
    }catch(error){
      if(googleIdentity!==identity)return;
      if(error?.code!=='SESSION_ENDED')return scheduleRenewal(60000);
      googleIdentity={...identity,cookie:undefined};sessionExpired=true;
      await writeSession(googleIdentity);
    }
  },delay??Math.max(5000,identity.expires-Date.now()-60000));
}
let openAccount=null;
async function openHistory(subject,cloudToken='',request=callBackend){
  await request('POST','/history/session',{subject,token:''});
  openAccount={subject,cloudToken,backingUp:false};
}
async function startBackup(request=callBackend){
  if(!openAccount?.cloudToken||openAccount.backingUp||!backupAccepted())return;
  const account=openAccount;
  try{await request('POST','/history/session',{subject:account.subject,token:account.cloudToken});account.backingUp=true;}
  catch{return;/* an answer is running; the next launch starts it */}
  void sendMissingProfile(account);
}
// A profile saved before the backup existed, or while offline, is sent once. An existing one may be newer, so it stays.
async function sendMissingProfile(account){
  try{
    const res=await fetch(CLOUD_HISTORY_ENDPOINT+'/profile',{headers:{'Authorization':'Bearer '+account.cloudToken,'Cache-Control':'no-store'},signal:AbortSignal.timeout(8000)});
    const profile=readProfile();
    if(res.status===404&&profile&&openAccount===account)await pushProfileToCloud(profile);
  }catch{/* offline; the next launch tries again */}
}
function activeCloudToken(){
  if(!CLOUD_HISTORY_ENDPOINT)return null;
  if(googleIdentity?.backup&&googleIdentity.expires>Date.now())return googleIdentity.token;
  if(publikVerified&&!publikLocked&&readAccount()?.method==='publik'){const c=publik.readCredential();if(c?.key)return c.key;}
  return null;
}
// Signed in, but without this computer's own token yet (offline, or the service was busy): an online copy may exist.
const onlineCopyOutOfReach=()=>!!CLOUD_HISTORY_ENDPOINT&&!!googleIdentity?.cookie&&!activeCloudToken();
async function pushProfileToCloud(profile){
  const tok=activeCloudToken();
  if(!tok)return;
  try{
    await fetch(CLOUD_HISTORY_ENDPOINT+'/profile',{
      method:'PUT',
      headers:{'Authorization':'Bearer '+tok,'Content-Type':'application/json','Cache-Control':'no-store'},
      body:JSON.stringify(profile),
      signal:AbortSignal.timeout(10000),
    });
  }catch{/* offline; the local profile remains saved */}
}
async function pullProfileFromCloud(){
  const tok=activeCloudToken();
  if(!tok)return null;
  try{
    const res=await fetch(CLOUD_HISTORY_ENDPOINT+'/profile',{
      headers:{'Authorization':'Bearer '+tok,'Cache-Control':'no-store'},
      signal:AbortSignal.timeout(8000),
    });
    if(!res.ok)return null;
    const p=await res.json();
    if(p&&typeof p.name==='string'&&Number.isInteger(p.birth_year)&&p.consent_version){
      await writeAtomic(profileFile(),JSON.stringify(p,null,2),{mode:0o600});
      await startBackup();
      return p;
    }
  }catch{}
  return null;
}
ipcMain.handle('bioez:profile-get', async (event) => {
  trusted(event);
  await accountReady;
  return readProfile() || await pullProfileFromCloud();
});
ipcMain.handle('bioez:profile-save', async (event, raw) => {
  trusted(event);
  const currentYear=new Date().getFullYear();
  const name=typeof raw?.name==='string'?raw.name.trim():'';
  const birthYear=Number(raw?.birth_year);
  const country=typeof raw?.country==='string'?raw.country.trim():'';
  const school=typeof raw?.school==='string'?raw.school.trim():'';
  const level=['school','undergraduate','graduate'].includes(raw?.level)?raw.level:null;
  const consentVersion=typeof raw?.consent_version==='string'?raw.consent_version.trim():'';
  const consentAt=typeof raw?.consent_at==='string'?raw.consent_at.trim():'';
  const updatesOptIn=!!raw?.updates_opt_in;
  if(!Number.isInteger(birthYear)||birthYear<1900||birthYear>currentYear){
    return {ok:false,message:`Enter a valid 4-digit birth year (1900–${currentYear}).`};
  }
  if(currentYear-birthYear<13){
    return {ok:false,blocked:true,message:'BioEZ is for ages 13 and older. Nothing has been saved.'};
  }
  if(!name||name.length>120)return {ok:false,message:'Enter your name to continue.'};
  if(!country||country.length>60)return {ok:false,message:'Choose your country.'};
  if(school.length>160)return {ok:false,message:'School name must be 160 characters or fewer.'};
  if(!level)return {ok:false,message:'Choose your study level.'};
  if(!consentVersion||!consentAt)return {ok:false,message:'Please agree to the Terms and Privacy Policy to continue.'};
  const profile={name,birth_year:birthYear,country,...(school?{school}:{}),level,consent_version:consentVersion,consent_at:consentAt,updates_opt_in:updatesOptIn};
  await writeAtomic(profileFile(),JSON.stringify(profile,null,2),{mode:0o600});
  if(backupAccepted())void pushProfileToCloud(profile);
  await startBackup();
  return {ok:true};
});
const sessionFile=()=>path.join(app.getPath('userData'),'session.bin');
let sessionExpired=false;
// isEncryptionAvailable() says a keychain exists, not that this app can use it (it may be locked, or its key may have
// changed). Encrypting something and reading it back is the only sure answer.
let keychainWorks=null;
function keychainUsable(){
  if(keychainWorks!==null)return keychainWorks;
  try{keychainWorks=!!safeStorage?.isEncryptionAvailable?.()&&safeStorage.decryptString(safeStorage.encryptString('probe'))==='probe';}
  catch{keychainWorks=false;}
  return keychainWorks;
}
async function writeSession(identity){
  try{
    if(!identity||!keychainUsable())return;
    const encrypted=safeStorage.encryptString(JSON.stringify(identity));
    await writeAtomic(sessionFile(),encrypted,{mode:0o600});
  }catch{/* session stays in memory only if OS keychain is unavailable */}
}
function readSession(){
  try{
    if(!keychainUsable())return null;
    const raw=require('node:fs').readFileSync(sessionFile());
    const data=JSON.parse(safeStorage.decryptString(raw));
    return data&&typeof data.subject==='string'&&typeof data.token==='string'&&Number.isFinite(data.expires)?data:null;
  }catch{return null;}
}
async function clearSession(){
  try{await fs.unlink(sessionFile());}catch{}
}
ipcMain.handle('bioez:account', async (event) => {
  trusted(event);
  await accountReady;
  // Smoke suites use a throwaway profile and skip sign-in, as they skip the publik gate.
  if(allowSkipSignIn(process.env,app.isPackaged)&&!allowTestSignInOverride(process.env,app.isPackaged))return {method:'test',google_ready:GOOGLE_READY,publik_ready:publik.hasAppToken(),profile_complete:true};
  const {expired,activeMethod}=getAccountSnapshot();
  const profile=readProfile();
  const trial=!activeMethod&&!expired&&isTrialEnabled()?{left:trialClient.left(),started:trialClient.started()}:undefined;
  return {
    method:activeMethod,
    account_key:activeMethod?accountKey():'',
    google_ready:GOOGLE_READY,
    publik_ready:publik.hasAppToken(),
    profile_complete:!!profile,
    name:profile?.name||googleIdentity?.name,
    email:googleIdentity?.email,
    ...(expired?{expired:true}:{}),
    ...(trial?{trial}:{}),
  };
});
ipcMain.handle('bioez:sign-out', async (event) => {
  trusted(event);
  // Leave the account's chats first; if an answer is still running this refuses, and nothing is half signed out.
  await backendReady;
  await callBackend('POST','/history/session',{});
  openAccount=null;
  publikVerified=false;
  publikLocked=false;
  if(googleIdentity?.backup)await fetch(CLOUD_HISTORY_ENDPOINT+'/session',{method:'DELETE',headers:{'Authorization':'Bearer '+googleIdentity.token},signal:AbortSignal.timeout(6000)}).catch(()=>{});
  googleIdentity=undefined;
  sessionExpired=false;
  await clearSession();
  try{await fs.unlink(accountFile());}catch{}
  return {ok:true};
});
ipcMain.handle('bioez:export-data', async (event) => {
  trusted(event);
  // Export local profile and study data; full cloud chat history requires approval via labez@duck.com.
  const expired = isAccountSessionExpired();
  let studyData = null;
  if (!expired) {
    try {
      await backendReady;
      studyData = await (await callBackend('GET', '/study/export')).json();
    } catch {}
  }
  const payload={exported_at:new Date().toISOString(),profile:readProfile(),study_data:studyData};
  const {canceled,filePath}=await dialog.showSaveDialog(window,{defaultPath:'bioez-profile.json',filters:[{name:'JSON',extensions:['json']}]});
  if(canceled||!filePath)return {ok:false,canceled:true};
  await fs.writeFile(filePath,JSON.stringify(payload,null,2),'utf8');
  return {ok:true};
});
ipcMain.handle('bioez:delete-all-chats', async (event) => {
  trusted(event);
  if(onlineCopyOutOfReach())throw new Error('Your online backup could not be reached, so nothing was deleted. Check your connection and try again.');
  await backendReady;
  let conversations=[];
  try{conversations=await (await callBackend('GET','/conversations')).json();}catch{}
  for(const c of Array.isArray(conversations)?conversations:[]){
    try{await callBackend('DELETE',`/conversations/${c.id}`);}catch{}
  }
  const tok=activeCloudToken();
  if(tok){
    try{await fetch(CLOUD_HISTORY_ENDPOINT+'/chats',{method:'DELETE',headers:{'Authorization':'Bearer '+tok,'Cache-Control':'no-store'},signal:AbortSignal.timeout(10000)});}catch{}
  }
  return {ok:true};
});
ipcMain.handle('bioez:delete-account', async (event, confirmText) => {
  trusted(event);
  if(confirmText!=='DELETE')return {ok:false,message:'Type DELETE to confirm account deletion.'};
  if(isAccountSessionExpired())return {ok:false,message:'Your session expired. Sign in again, then delete the account.'};
  const tok=activeCloudToken();
  if(!tok&&onlineCopyOutOfReach())return {ok:false,message:'Your online backup could not be reached, so nothing was deleted. Check your connection and try again.'};
  if(tok){
    // Stop the backup first, so nothing is sent while the online copy is being deleted.
    try{
      await backendReady;await callBackend('POST','/history/session',{subject:openAccount?.subject||readAccount()?.subject,token:''});
      if(openAccount)openAccount.backingUp=false;
      const res=await fetch(CLOUD_HISTORY_ENDPOINT+'/account',{method:'DELETE',headers:{'Authorization':'Bearer '+tok,'Cache-Control':'no-store'},signal:AbortSignal.timeout(30000)});
      if(!res.ok)throw new Error();
    }catch{await startBackup();return {ok:false,message:'Your online backup could not be deleted, so the account was kept. Try again.'};}
  }
  openAccount=null;
  publikVerified=false;
  publikLocked=false;
  try{await backendReady;await callBackend('DELETE','/study/data');}
  catch{return {ok:false,message:'Your study data could not be deleted, so the account was kept. Try again.'};}
  googleIdentity=undefined;
  sessionExpired=false;
  await clearSession();
  try{await fs.unlink(profileFile());}catch{}
  try{await fs.unlink(accountFile());}catch{}
  await backendReady;
  await callBackend('POST','/history/session',{});
  return {ok:true};
});
function publikHistorySession(result){
  if(result?.wallet?.claim_state!=='claimed')return null;
  const key=result?.key;
  if(typeof key!=='string'||!key.startsWith('pk_'))return null;
  const handle=typeof result?.wallet?.account?.handle==='string'&&result.wallet.account.handle.trim()?result.wallet.account.handle.trim().toLowerCase():null;
  const keyHash=createHash('sha256').update(key).digest('hex');
  // Keep one identity for the same key, even when Publik leaves out the handle.
  const saved=readAccount();
  if(saved?.method==='publik'&&saved.key_hash===keyHash&&saved.subject)return {subject:saved.subject,token:key,key_hash:keyHash};
  const id=createHash('sha256').update(handle?'handle:'+handle:'key:'+keyHash).digest('hex').slice(0,32);
  return {subject:'publik-'+id,token:key,key_hash:keyHash};
}
ipcMain.handle('bioez:auth-reset-password', async (event, email) => {
  trusted(event);
  try{return await require('./google-auth.cjs').requestPasswordReset(email);}
  catch(e){return {ok:false,message:e?.message||'Could not send reset email.'};}
});
ipcMain.handle('bioez:auth-verify-email', async (event, email) => {
  trusted(event);
  try{return await require('./google-auth.cjs').sendVerificationEmail(email);}
  catch(e){return {ok:false,message:e?.message||'Could not send confirmation email.'};}
});
let signInAttempt;
ipcMain.handle('bioez:sign-in-cancel', event => { trusted(event); signInAttempt?.abort(); });
ipcMain.handle('bioez:sign-in', async (event, method, credentials) => {
  trusted(event);
  signInAttempt?.abort();
  const attempt=signInAttempt=new AbortController();
  let historyPayload={};
  const previousIdentity=googleIdentity;
  sessionExpired=false;
  try{
    if(method==='google'){
      googleIdentity=await require('./google-auth.cjs').googleSignIn(url=>shell.openExternal(url),'google',attempt.signal);
      historyPayload={subject:googleIdentity.subject,token:googleIdentity.token};
    }else if(method==='email'){
      if(credentials&&typeof credentials==='object'){
        googleIdentity=await require('./google-auth.cjs').emailSignIn({email:credentials.email,password:credentials.password,mode:credentials.mode==='signup'?'signup':'login'});
      }else{
        googleIdentity=await require('./google-auth.cjs').googleSignIn(url=>shell.openExternal(url),'email',attempt.signal);
      }
      historyPayload={subject:googleIdentity.subject,token:googleIdentity.token};
    }else if(method==='publik'){
      if(!publik.hasAppToken())return {ok:false,code:'PUBLIK_NOT_CONFIGURED',message:'Publik isn’t set up in this build of BioEZ yet. Use Google or email, or try again in a later version.'};
      const publikSession=await publik.ensureSignedIn(publikUI);
      await backendReady;
      historyPayload=publikHistorySession(publikSession);
      if(!historyPayload)return {ok:false,message:'Publik sign-in did not finish. Try again.'};
    }else return {ok:false,message:'Unknown sign-in method.'};
  }catch(e){
    googleIdentity=previousIdentity;
    const offline=e?.message==='fetch failed'||e?.name==='TimeoutError';
    return {ok:false,...(typeof e?.code==='string'?{code:e.code}:{}),message:offline?'BioEZ needs internet to sign in. Check your connection and try again.':e?.message||'Sign-in did not finish. Try again.'};
  }
  if(method!=='publik'){googleIdentity=await registerComputer(googleIdentity);historyPayload.token=googleIdentity.backup?googleIdentity.token:'';}
  const {subject,token,key_hash}=historyPayload;
  try{await openHistory(subject,token);}
  catch(e){googleIdentity=previousIdentity;return {ok:false,message:e?.message||'Could not open this account. Try again.'};}
  if(method==='google'||method==='email'){
    publikVerified=false;
    publikLocked=false;
    await writeSession(googleIdentity);
    await matchServiceToSignIn(method);
  }else{
    publikVerified=true;
    publikLocked=false;
    googleIdentity=undefined;
    await clearSession();
    await matchServiceToSignIn('publik');
  }
  await writeAccount({method,subject,...(key_hash?{key_hash}:{})});
  scheduleRenewal();
  return {ok:true,config:stripTrialShimConfig(await (await callBackend('GET','/config')).json())};
});
const handleFatalError = createFatalErrorHandler({
  onCleanup: () => {
    stopping = true;
    activeRequest?.abort();
    trialClient.dispose();
    dictation.dispose();
    modelLoader.dispose();
    try { captureBridge.stop(); } catch {}
    try { child?.kill(); } catch {}
    try { if (appTray) { appTray.destroy(); appTray = null; } } catch {}
  },
  showErrorBox: (title, message) => dialog.showErrorBox(title, message),
  exit: code => app.exit(code),
});
const handleUnhandledRejection = createUnhandledRejectionHandler();
process.on('uncaughtException', handleFatalError);
process.on('unhandledRejection', handleUnhandledRejection);
// Report a Bug: the page's button, the Help and Dock menus on Mac, and the taskbar menu on Windows.
if (process.platform === 'win32' && typeof app.setAppUserModelId === 'function') app.setAppUserModelId('org.bioez.desktop');
setupReport({
  slug: publik.APP_SLUG, app: 'BioEZ', url: `${publik.resolvePublikEnv().origin}/api/report`,
  // Only someone signed in with Publik has their key sent along, so Publik can answer them.
  key: () => readAccount()?.method === 'publik' ? publik.readCredential()?.key : null,
});
if (allowPublikSelfTest(process.env, app.isPackaged)) {
  // Builder self-test: run Publik provisioning and wallet check and exit immediately
  // without opening windows, starting the backend, or reading saved account or chats.
  void publik.ensureSignedIn(publikUI).then(() => process.exit(1), () => process.exit(1));
} else if (!app.requestSingleInstanceLock()) app.quit();
else {
  app.on('second-instance',() => {if(window&&!window.isDestroyed()){window.restore();window.focus();}});
  app.whenReady().then(() => {
    nativeTheme.themeSource='dark';
    // Paint the lightweight shell immediately while Python, auth, and cloud sync warm up asynchronously.
    backendReady=startBackend();
    createWindow();
    loadApp();
    // Test harnesses (smoke suites with an isolated temp profile) skip the gate; normal installs never do.
    // Returning publik users always open their own history (never the shared store), even without an app token;
    // everyone else meets the sign-in screen or restores their safeStorage session asynchronously behind the painted shell.
    const savedAccount=readAccount();
    const savedMethod=savedAccount?.method;
    const skipGate=isSkipGateActive();
    let gate=Promise.resolve();
    if(!skipGate&&savedMethod==='publik'){
      gate=restoreReturningPublikAccount({
        savedAccount,
        hasAppToken:publik.hasAppToken(),
        allowSelfTest:false,
        ensureSignedIn:()=>publik.ensureSignedIn(publikUI),
        toHistorySession:publikHistorySession,
        waitForBackend:()=>backendReady,
        openHistory,
        matchService:matchServiceToSignIn,
        writeAccount,
        setPublikState:({verified,locked})=>{publikVerified=verified;publikLocked=locked;},
      });
    }else if(!skipGate&&(savedMethod==='google'||savedMethod==='email')){
      const restored=readSession();
      if(restored)gate=(async()=>{
        const identity=await restoreIdentity(restored,renewal);
        if(!identity){sessionExpired=true;return clearSession();}
        if(identity!==restored)await writeSession(identity);
        googleIdentity=identity;
        try{
          await backendReady;
          await openHistory(identity.subject,identity.backup?identity.token:'');
          await writeAccount({method:savedMethod,subject:identity.subject});
          scheduleRenewal();
        }catch{googleIdentity=undefined;sessionExpired=true;}
      })();
    }
    accountReady=gate.then(()=>{}).catch(()=>{});
    // The browser extension is not released yet, so installed copies do not listen for it.
    if(!app.isPackaged)captureBridge.start();
    appTray = createAppTray({
      Tray, Menu, nativeImage, root,
      onShow: () => focusApp('show'),
      onNewChat: () => focusApp('new-chat'),
      onReport: openReport,
      onQuit: () => app.quit(),
    });
    backendReady.catch(error=>{if(!stopping){dialog.showErrorBox('BioEZ could not start',error.message);app.quit();}});
    app.on('activate',()=>{if(BrowserWindow.getAllWindows().length===0){createWindow();loadApp();}});
  }).catch(error=>{dialog.showErrorBox('BioEZ could not start',error.message);app.quit();});
  app.on('window-all-closed',() => app.quit());
  app.on('before-quit',() => {stopping=true;activeRequest?.abort();trialClient.dispose();dictation.dispose();modelLoader.dispose();try{captureBridge.stop();}catch{}child?.kill();if(appTray){appTray.destroy();appTray=null;}});
}
