'use strict';

// Offline voice dictation backed by verified Hugging Face dictation packs
// (downloaded on first use into <userData>/hf-assets/dictation/<sha256>/)
// or a locally installed whisper-cli + ggml model.

const fs = require('node:fs');
const os = require('node:os');
const path = require('node:path');
const { spawn } = require('node:child_process');
const {
  AssetError,
  plainError,
  currentTarget,
  loadManifest,
  resolveEntry,
  isInstalledArchive,
  downloadVerifiedArchive,
} = require('./hf-assets.cjs');

const MODEL_NAME = 'ggml-tiny.en-q5_1.bin';
const MAX_WAV_BYTES = 12 * 1024 * 1024; // ~6 minutes of 16 kHz mono PCM16
const MAX_BASE64_CHARS = Math.ceil((MAX_WAV_BYTES * 4) / 3) + 64;
const DEFAULT_MANIFEST_PATH = path.join(__dirname, '..', 'shared', 'hf-assets-manifest.json');

function isRegularFile(filePath, minBytes = 1) {
  try {
    const st = fs.statSync(filePath);
    return st.isFile() && st.size >= minBytes;
  } catch {
    return false;
  }
}

function binaryNameFor(platform) {
  return platform === 'win32' ? 'whisper-cli.exe' : 'whisper-cli';
}

function findOwnCopy({ userDataDir, resourcesPath, platform = process.platform }) {
  const exeName = binaryNameFor(platform);
  const binaryCandidates = [
    ...(resourcesPath ? [path.join(resourcesPath, 'whisper', exeName)] : []),
    ...(platform === 'win32' ? [] : ['/opt/homebrew/bin/whisper-cli', '/usr/local/bin/whisper-cli', '/usr/bin/whisper-cli']),
  ];
  const binary = binaryCandidates.find(candidate => isRegularFile(candidate));
  if (!binary) return null;

  const modelCandidates = [
    ...(userDataDir ? [path.join(userDataDir, 'models', MODEL_NAME)] : []),
    path.join(os.homedir(), 'Library', 'Application Support', 'BioEZ', 'models', MODEL_NAME),
    ...(resourcesPath ? [path.join(resourcesPath, 'models', MODEL_NAME)] : []),
  ];
  const model = modelCandidates.find(candidate => isRegularFile(candidate, 1_000_000));
  return model ? { binary, model } : null;
}

function runWhisper(binary, modelPath, wavBuffer, timeoutMs = 60_000) {
  return new Promise((resolve, reject) => {
    // Run inside the model's directory and pipe WAV bytes via stdin so audio
    // never touches /tmp and paths with spaces or special characters stay clean.
    const args = ['-m', path.basename(modelPath), '-f', '-', '-of', 'text', '-nt', '-np', '-l', 'en'];
    const child = spawn(binary, args, {
      cwd: path.dirname(modelPath),
      stdio: ['pipe', 'pipe', 'pipe'],
      windowsHide: true,
    });

    const stdoutChunks = [];
    let stderr = '';
    let settled = false;

    const finish = (err, value) => {
      if (settled) return;
      settled = true;
      clearTimeout(timer);
      if (err) reject(err);
      else resolve(value);
    };

    const deadlineMs = Math.max(10, Math.round(timeoutMs + wavBuffer.length / 32));
    const timer = setTimeout(() => {
      try { child.kill('SIGKILL'); } catch {}
      finish(new Error('Voice transcription timed out.'));
    }, deadlineMs);

    child.stdout.on('data', chunk => {
      stdoutChunks.push(chunk);
    });
    child.stderr.on('data', chunk => {
      if (stderr.length < 4096) stderr += chunk.toString('utf8');
    });
    child.stdin.on('error', () => {
      // Child exited before reading all of stdin; the close handler reports failure.
    });
    child.on('error', err => {
      finish(new Error(err?.code === 'ENOENT' ? 'whisper-cli is not installed.' : 'Could not run voice transcription.'));
    });
    child.on('close', (code, signal) => {
      if (code !== 0 || signal) {
        const detail = stderr.trim().slice(-160);
        finish(new Error(detail || 'Voice transcription failed.'));
        return;
      }
      const cleaned = Buffer.concat(stdoutChunks)
        .toString('utf8')
        .split('\n')
        .map(line => line.trim())
        .filter(line => line && !/^\[BLANK_AUDIO\]$/i.test(line))
        .join(' ')
        .trim();
      finish(null, cleaned);
    });

    child.stdin.end(wavBuffer);
  });
}

function decodeAndValidateWav(wavBase64) {
  if (typeof wavBase64 !== 'string' || !wavBase64) {
    throw new Error('No audio recorded.');
  }
  if (wavBase64.length > MAX_BASE64_CHARS) {
    throw new Error('Recording is empty or too long (max ~6 minutes).');
  }
  const wav = Buffer.from(wavBase64, 'base64');
  if (wav.length < 44 || wav.length > MAX_WAV_BYTES) {
    throw new Error('Recording is empty or too long (max ~6 minutes).');
  }
  if (wav.toString('ascii', 0, 4) !== 'RIFF' || wav.toString('ascii', 8, 12) !== 'WAVE') {
    throw new Error('Invalid audio format.');
  }
  return wav;
}

function createDictation({
  userDataDir,
  resourcesPath,
  platform = process.platform,
  arch = process.arch,
  manifestPath = DEFAULT_MANIFEST_PATH,
  fetchImpl,
  sendStatus = () => {},
  findOwn = findOwnCopy,
  timeoutMs = 60_000,
  options = {},
} = {}) {
  const exeName = binaryNameFor(platform);
  const requiredFiles = [exeName, MODEL_NAME];
  let activeDownload = null;
  let activeController = null;
  let progressState = null;
  let errorMessage = null;
  let disposed = false;

  function resolveDictationEntry() {
    const target = currentTarget(platform, arch);
    if (!target) return null;
    const manifest = loadManifest(manifestPath);
    if (!manifest) return null;
    return resolveEntry(manifest, 'dictation', target);
  }

  function findDownloadedPack(entry = resolveDictationEntry()) {
    if (!entry || !userDataDir) return null;
    const homeDir = path.join(userDataDir, 'hf-assets', 'dictation', entry.sha256);
    if (!isInstalledArchive(homeDir, entry.sha256, requiredFiles)) return null;
    return {
      binary: path.join(homeDir, exeName),
      model: path.join(homeDir, MODEL_NAME),
    };
  }

  function findInstalledPair(entry = resolveDictationEntry()) {
    return findDownloadedPack(entry) || findOwn({ userDataDir, resourcesPath, platform });
  }

  function emit(nextStatus) {
    if (!disposed) sendStatus(nextStatus);
  }

  function status() {
    const entry = resolveDictationEntry();
    if (findInstalledPair(entry)) {
      return { available: true, state: 'ready', model: MODEL_NAME };
    }
    if (!entry) {
      return { available: false, state: 'unavailable', model: null };
    }
    if (progressState) {
      return {
        available: true,
        state: progressState.state,
        ...(progressState.percent !== undefined ? { percent: progressState.percent } : {}),
        ...(progressState.received !== undefined ? { received: progressState.received } : {}),
        total: entry.size,
        model: MODEL_NAME,
      };
    }
    if (errorMessage) {
      return {
        available: true,
        state: 'error',
        message: errorMessage,
        total: entry.size,
        model: MODEL_NAME,
      };
    }
    return {
      available: true,
      state: 'missing',
      total: entry.size,
      model: MODEL_NAME,
    };
  }

  function download() {
    const entry = resolveDictationEntry();
    if (findInstalledPair(entry)) {
      return Promise.resolve({ available: true, state: 'ready', model: MODEL_NAME });
    }
    if (!entry) {
      return Promise.resolve({ available: false, state: 'unavailable', model: null });
    }
    if (activeDownload && activeController && !activeController.signal.aborted) return activeDownload;

    const controller = new AbortController();
    activeController = controller;
    errorMessage = null;
    progressState = { state: 'checking', percent: 0, received: 0 };
    emit(status());

    const destDir = path.join(userDataDir, 'hf-assets', 'dictation');
    activeDownload = (async () => {
      try {
        await downloadVerifiedArchive({
          url: entry.url,
          size: entry.size,
          unpacked: entry.unpacked,
          sha256: entry.sha256,
          destDir,
          requiredFiles,
          signal: controller.signal,
          fetchImpl,
          onProgress: progress => {
            if (activeController !== controller) return;
            progressState = {
              state: progress.state,
              ...(progress.percent !== undefined ? { percent: progress.percent } : {}),
              ...(progress.received !== undefined ? { received: progress.received } : {}),
            };
            emit(status());
          },
          options: { ...options, platform },
        });
        progressState = null;
        errorMessage = null;
      } catch (error) {
        progressState = null;
        if (controller.signal.aborted || error?.code === 'cancelled') {
          errorMessage = null;
        } else {
          errorMessage = plainError(error).message;
        }
      } finally {
        if (activeController === controller) {
          activeController = null;
          activeDownload = null;
        }
      }
      const finalStatus = status();
      emit(finalStatus);
      return finalStatus;
    })();

    return activeDownload;
  }

  function cancel() {
    if (activeController) {
      const controller = activeController;
      activeController = null;
      activeDownload = null;
      controller.abort(new AssetError('cancelled'));
      progressState = null;
      errorMessage = null;
    }
    return status();
  }

  async function transcribe(wavBase64) {
    const wav = decodeAndValidateWav(wavBase64);
    const pair = findInstalledPair();
    if (!pair) {
      throw new Error(`Offline speech model (${MODEL_NAME}) is not installed.`);
    }
    return runWhisper(pair.binary, pair.model, wav, timeoutMs);
  }

  function dispose() {
    disposed = true;
    if (activeController) {
      activeController.abort(new AssetError('cancelled'));
    }
  }

  return {
    status,
    download,
    cancel,
    transcribe,
    dispose,
  };
}

function whisperStatus({ userDataDir, resourcesPath, manifestPath, platform, arch } = {}) {
  return createDictation({ userDataDir, resourcesPath, manifestPath, platform, arch }).status();
}

async function transcribeWav({ wavBase64, userDataDir, resourcesPath, manifestPath, platform, arch, timeoutMs } = {}) {
  return createDictation({ userDataDir, resourcesPath, manifestPath, platform, arch, timeoutMs }).transcribe(wavBase64);
}

module.exports = {
  MODEL_NAME,
  MAX_WAV_BYTES,
  findOwnCopy,
  createDictation,
  whisperStatus,
  transcribeWav,
};
