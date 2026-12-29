const { contextBridge, ipcRenderer } = require('electron');
contextBridge.exposeInMainWorld('bioez', {
  platform: process.platform,
  account: () => ipcRenderer.invoke('bioez:account'),
  signIn: (method, credentials) => ipcRenderer.invoke('bioez:sign-in', method, credentials),
  cancelSignIn: () => ipcRenderer.invoke('bioez:sign-in-cancel'),
  resetPassword: email => ipcRenderer.invoke('bioez:auth-reset-password', email),
  sendVerificationEmail: email => ipcRenderer.invoke('bioez:auth-verify-email', email),
  signOut: () => ipcRenderer.invoke('bioez:sign-out'),
  exportData: () => ipcRenderer.invoke('bioez:export-data'),
  deleteAllChats: () => ipcRenderer.invoke('bioez:delete-all-chats'),
  deleteAccount: confirmText => ipcRenderer.invoke('bioez:delete-account', confirmText),
  getProfile: () => ipcRenderer.invoke('bioez:profile-get'),
  saveProfile: profile => ipcRenderer.invoke('bioez:profile-save', profile),
  appInfo: () => ipcRenderer.invoke('bioez:app-info'),
  deviceInfo: () => ipcRenderer.invoke('bioez:device-info'),
  credits: () => ipcRenderer.invoke('bioez:credits'),
  license: id => ipcRenderer.invoke('bioez:license',id),
  openCreditSource: id => ipcRenderer.invoke('bioez:credit-source',id),
  checkUpdates: () => ipcRenderer.invoke('bioez:updates'),
  downloadUpdate: () => ipcRenderer.invoke('bioez:update-download'),
  installUpdate: () => ipcRenderer.invoke('bioez:update-install'),
  onUpdate: (callback) => {
    const listener = (_event, value) => callback(value);
    ipcRenderer.on('bioez:update', listener);
    return () => ipcRenderer.removeListener('bioez:update', listener);
  },
  request: (command, payload) => ipcRenderer.invoke('bioez:request', command, payload),
  chat: (payload) => ipcRenderer.invoke('bioez:chat', payload),
  cancel: () => ipcRenderer.invoke('bioez:cancel'),
  appearance: () => ipcRenderer.invoke('bioez:appearance'),
  windowAction: action => ipcRenderer.invoke('bioez:window', action),
  publikPlan: () => ipcRenderer.invoke('bioez:publik-plan'),
  publikStatus: () => ipcRenderer.invoke('bioez:publik-status'),
  publikUse: (use) => ipcRenderer.invoke('bioez:publik-use', !!use),
  onHistoryChanged: listener => {const handler=()=>listener();ipcRenderer.on('bioez:history-changed',handler);return ()=>ipcRenderer.removeListener('bioez:history-changed',handler);},
  pickImage: () => ipcRenderer.invoke('bioez:pick-image'),
  saveImage: (payload) => ipcRenderer.invoke('bioez:save-image', payload),
  saveText: text => ipcRenderer.invoke('bioez:save-text', text),
  openReference: url => ipcRenderer.invoke('bioez:open-reference', url),
  openLink: url => ipcRenderer.invoke('bioez:open-link', url),
  zoom: action => ipcRenderer.invoke('bioez:zoom', action),
  whisperStatus: () => ipcRenderer.invoke('bioez:whisper-status'),
  whisperDownload: () => ipcRenderer.invoke('bioez:whisper-download'),
  whisperCancel: () => ipcRenderer.invoke('bioez:whisper-cancel'),
  onWhisperStatus: (callback) => {
    const listener = (_event, value) => callback(value);
    ipcRenderer.on('bioez:whisper-status-event', listener);
    return () => ipcRenderer.removeListener('bioez:whisper-status-event', listener);
  },
  transcribe: wavBase64 => ipcRenderer.invoke('bioez:transcribe', wavBase64),
  loadModel: id => ipcRenderer.invoke('bioez:load-model', id),
  cancelModel: id => ipcRenderer.invoke('bioez:cancel-model', id),
  onModelStatus: (callback) => {
    const listener = (_event, value) => callback(value);
    ipcRenderer.on('bioez:model-status', listener);
    return () => ipcRenderer.removeListener('bioez:model-status', listener);
  },
  onShellAction: (callback) => {
    const listener = (_event, value) => callback(value);
    ipcRenderer.on('bioez:shell-action', listener);
    return () => ipcRenderer.removeListener('bioez:shell-action', listener);
  },
  signInOpenRouter: () => ipcRenderer.invoke('bioez:openrouter-signin'),
  onBackdrop: (callback) => {
    const listener = (_event, value) => callback(value);
    ipcRenderer.on('bioez:backdrop', listener);
    return () => ipcRenderer.removeListener('bioez:backdrop', listener);
  },
  onEvent: (callback) => {
    const listener = (_event, value) => callback(value);
    ipcRenderer.on('bioez:event', listener);
    return () => ipcRenderer.removeListener('bioez:event', listener);
  }
});
// Publik's Report a Bug page (frontend/src/publik-report.js).
contextBridge.exposeInMainWorld('publikReportBridge', {
  info: ipcRenderer.sendSync('publik-report:info'),
  send: report => ipcRenderer.invoke('publik-report:send', report),
  keep: draft => ipcRenderer.send('publik-report:draft', draft),
  onOpen: open => { ipcRenderer.on('publik-report:open', () => open()); ipcRenderer.send('publik-report:ready'); },
});
