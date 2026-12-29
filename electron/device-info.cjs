const os = require('node:os');

function recommendLocalModel(totalMemGB) {
  if (totalMemGB >= 24) return '14B to 32B local models (Ollama)';
  if (totalMemGB >= 14) return '7B to 14B local models (Ollama)';
  if (totalMemGB >= 7) return '3B to 8B local models (Ollama)';
  return '1B to 3B lightweight models (Ollama)';
}

/**
 * Local-only device summary built strictly from Node's built-in os and Intl APIs.
 * Never makes network calls and is never uploaded to any server.
 */
function getDeviceInfo(overrides = {}) {
  const totalMemBytes = typeof overrides.totalMemBytes === 'number' ? overrides.totalMemBytes : os.totalmem();
  const totalMemGB = Math.round((totalMemBytes / (1024 ** 3)) * 10) / 10;
  const resolved = Intl.DateTimeFormat().resolvedOptions();
  const cpus = os.cpus();
  return {
    platform: overrides.platform || process.platform,
    arch: overrides.arch || process.arch,
    osRelease: overrides.osRelease || os.release(),
    totalMemGB,
    cpuCores: typeof overrides.cpuCores === 'number' ? overrides.cpuCores : (Array.isArray(cpus) ? cpus.length : 0),
    locale: overrides.locale || resolved.locale || 'unknown',
    timezone: overrides.timezone || resolved.timeZone || 'unknown',
    recommendedLocalModel: recommendLocalModel(totalMemGB),
  };
}

module.exports = { getDeviceInfo, recommendLocalModel };
