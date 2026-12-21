const fs = require('node:fs');
const fsp = require('node:fs/promises');
const os = require('node:os');
const path = require('node:path');
const { spawn } = require('node:child_process');

const MODEL_NAME = 'ggml-tiny.en-q5_1.bin';
const MAX_WAV_BYTES = 12 * 1024 * 1024; // ~6 minutes of 16 kHz mono PCM16

function findWhisperBinary(resourcesPath) {
  const candidates = [
    ...(resourcesPath ? [path.join(resourcesPath, 'whisper', process.platform === 'win32' ? 'whisper-cli.exe' : 'whisper-cli')] : []),
    '/opt/homebrew/bin/whisper-cli',
    '/usr/local/bin/whisper-cli',
    '/usr/bin/whisper-cli',
  ];
  for (const candidate of candidates) {
    try {
      if (fs.existsSync(candidate)) return candidate;
    } catch {}
  }
  return 'whisper-cli';
}

function findModelPath(userDataDir, resourcesPath) {
  const candidates = [
    ...(userDataDir ? [path.join(userDataDir, 'models', MODEL_NAME)] : []),
    path.join(os.homedir(), 'Library', 'Application Support', 'BioEZ', 'models', MODEL_NAME),
    ...(resourcesPath ? [path.join(resourcesPath, 'models', MODEL_NAME)] : []),
  ];
  for (const candidate of candidates) {
    try {
      if (fs.existsSync(candidate) && fs.statSync(candidate).size > 1_000_000) return candidate;
    } catch {}
  }
  return null;
}

function whisperStatus({ userDataDir, resourcesPath }) {
  const binary = findWhisperBinary(resourcesPath);
  const model = findModelPath(userDataDir, resourcesPath);
  const binaryFound = binary === 'whisper-cli' ? false : fs.existsSync(binary);
  return { available: binaryFound && !!model, model: model ? MODEL_NAME : null };
}

function runWhisper(binary, modelPath, wavPath) {
  return new Promise((resolve, reject) => {
    const args = ['-m', modelPath, '-f', wavPath, '-nt', '-np', '-l', 'en'];
    const proc = spawn(binary, args, { stdio: ['ignore', 'pipe', 'pipe'], windowsHide: true });
    let stdout = '';
    let stderr = '';
    const timer = setTimeout(() => {
      try { proc.kill('SIGKILL'); } catch {}
      reject(new Error('Voice transcription timed out.'));
    }, 60_000);
    proc.stdout.on('data', chunk => { stdout += chunk.toString('utf8'); });
    proc.stderr.on('data', chunk => { stderr += chunk.toString('utf8'); });
    proc.on('error', err => {
      clearTimeout(timer);
      reject(new Error(err.code === 'ENOENT' ? 'whisper-cli is not installed.' : 'Could not run voice transcription.'));
    });
    proc.on('close', code => {
      clearTimeout(timer);
      if (code !== 0) {
        reject(new Error(stderr.trim().slice(-160) || 'Voice transcription failed.'));
        return;
      }
      const cleaned = stdout
        .split('\n')
        .map(line => line.trim())
        .filter(line => line && !/^\[BLANK_AUDIO\]$/i.test(line))
        .join(' ')
        .trim();
      resolve(cleaned);
    });
  });
}

async function transcribeWav({ wavBase64, userDataDir, resourcesPath }) {
  if (typeof wavBase64 !== 'string' || !wavBase64) {
    throw new Error('No audio recorded.');
  }
  const bytes = Buffer.from(wavBase64, 'base64');
  if (bytes.length < 44 || bytes.length > MAX_WAV_BYTES) {
    throw new Error('Recording is empty or too long (max ~6 minutes).');
  }
  if (bytes.toString('ascii', 0, 4) !== 'RIFF' || bytes.toString('ascii', 8, 12) !== 'WAVE') {
    throw new Error('Invalid audio format.');
  }
  const modelPath = findModelPath(userDataDir, resourcesPath);
  if (!modelPath) {
    throw new Error(`Offline speech model (${MODEL_NAME}) is not installed.`);
  }
  const binary = findWhisperBinary(resourcesPath);
  const tmpFile = path.join(os.tmpdir(), `bioez-voice-${Date.now()}-${Math.random().toString(16).slice(2)}.wav`);
  try {
    await fsp.writeFile(tmpFile, bytes, { mode: 0o600 });
    return await runWhisper(binary, modelPath, tmpFile);
  } finally {
    await fsp.unlink(tmpFile).catch(() => {});
  }
}

module.exports = {
  MODEL_NAME,
  whisperStatus,
  transcribeWav,
};
