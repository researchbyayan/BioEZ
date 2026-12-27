import fs from 'node:fs';
import path from 'node:path';
import { fileURLToPath } from 'node:url';

const root = path.resolve(path.dirname(fileURLToPath(import.meta.url)), '..');

const MB = 1024 * 1024;
const BUDGETS = {
  dist: 32 * MB, // About 16 MiB of this is licence text. 3D diagram models (.glb) are fetched on demand from Hugging Face instead of bundled in dist/
  backend: 350 * MB,
  installer: 250_000_000,
};

function formatBytes(bytes) {
  if (bytes >= MB) {
    return `${(bytes / MB).toFixed(2)} MiB`;
  }
  if (bytes >= 1024) {
    return `${(bytes / 1024).toFixed(1)} KiB`;
  }
  return `${bytes} B`;
}

function dirSize(target) {
  if (!fs.existsSync(target)) return null;
  let total = 0;
  const stack = [target];
  while (stack.length > 0) {
    const current = stack.pop();
    const stat = fs.lstatSync(current);
    if (stat.isSymbolicLink()) continue;
    if (stat.isDirectory()) {
      for (const entry of fs.readdirSync(current)) {
        stack.push(path.join(current, entry));
      }
    } else if (stat.isFile()) {
      total += stat.size;
    }
  }
  return total;
}

function topAssets(dir, limit = 10) {
  if (!fs.existsSync(dir)) return [];
  const files = [];
  const stack = [dir];
  while (stack.length > 0) {
    const current = stack.pop();
    const stat = fs.lstatSync(current);
    if (stat.isSymbolicLink()) continue;
    if (stat.isDirectory()) {
      for (const entry of fs.readdirSync(current)) {
        stack.push(path.join(current, entry));
      }
    } else if (stat.isFile()) {
      files.push({
        rel: path.relative(dir, current).replace(/\\/g, '/'),
        size: stat.size,
      });
    }
  }
  files.sort((a, b) => b.size - a.size);
  return files.slice(0, limit);
}

function findBackendPackage(backendDir, name) {
  const candidates = [
    path.join(backendDir, '_internal', name),
    path.join(backendDir, name),
  ];
  for (const candidate of candidates) {
    const size = dirSize(candidate);
    if (size !== null) {
      return { rel: path.relative(root, candidate).replace(/\\/g, '/'), size };
    }
  }
  return null;
}

function findInstallers(releaseDir) {
  if (!fs.existsSync(releaseDir)) return [];
  const exts = new Set(['.dmg', '.exe', '.appimage']);
  const found = [];
  for (const entry of fs.readdirSync(releaseDir, { withFileTypes: true })) {
    if (!entry.isFile()) continue;
    const ext = path.extname(entry.name).toLowerCase();
    if (!exts.has(ext)) continue;
    const full = path.join(releaseDir, entry.name);
    const stat = fs.lstatSync(full);
    found.push({ name: entry.name, size: stat.size });
  }
  found.sort((a, b) => b.size - a.size);
  return found;
}

const lines = [];
const warnings = [];

lines.push('## Build Size Report');
lines.push('');
lines.push('| Artifact | Size | Budget / Note |');
lines.push('| --- | ---: | --- |');

// dist/
const distDir = path.join(root, 'dist');
const distBytes = dirSize(distDir);
if (distBytes !== null) {
  const over = distBytes > BUDGETS.dist;
  const note = over
    ? `WARN: over ${formatBytes(BUDGETS.dist)} budget`
    : `OK (budget ${formatBytes(BUDGETS.dist)})`;
  if (over) warnings.push(`dist/ is ${formatBytes(distBytes)} (budget ${formatBytes(BUDGETS.dist)})`);
  lines.push(`| \`dist/\` | ${formatBytes(distBytes)} | ${note} |`);
} else {
  lines.push('| `dist/` | - | not present |');
}

// backend-dist/bioez-backend/
const backendDir = path.join(root, 'backend-dist/bioez-backend');
const backendBytes = dirSize(backendDir);
if (backendBytes !== null) {
  const over = backendBytes > BUDGETS.backend;
  const note = over
    ? `WARN: over ${formatBytes(BUDGETS.backend)} budget`
    : `OK (budget ${formatBytes(BUDGETS.backend)})`;
  if (over) {
    warnings.push(
      `backend-dist/bioez-backend/ is ${formatBytes(backendBytes)} (budget ${formatBytes(BUDGETS.backend)})`
    );
  }
  lines.push(`| \`backend-dist/bioez-backend/\` | ${formatBytes(backendBytes)} | ${note} |`);

  for (const pkg of ['Bio', 'numpy', 'PIL']) {
    const info = findBackendPackage(backendDir, pkg);
    if (info) {
      lines.push(`| \`${info.rel}/\` | ${formatBytes(info.size)} | backend package |`);
    } else {
      lines.push(`| \`backend-dist/bioez-backend/_internal/${pkg}/\` | - | not present |`);
    }
  }
} else {
  lines.push('| `backend-dist/bioez-backend/` | - | not present |');
}

// release/ installers
const releaseDir = path.join(root, 'release');
const installers = findInstallers(releaseDir);
if (installers.length > 0) {
  for (const inst of installers) {
    const over = inst.size > BUDGETS.installer;
    const note = over
      ? `WARN: over ${formatBytes(BUDGETS.installer)} budget`
      : `OK (budget ${formatBytes(BUDGETS.installer)})`;
    if (over) {
      warnings.push(
        `release/${inst.name} is ${formatBytes(inst.size)} (budget ${formatBytes(BUDGETS.installer)})`
      );
    }
    lines.push(`| \`release/${inst.name}\` | ${formatBytes(inst.size)} | ${note} |`);
  }
} else {
  lines.push('| `release/` installers (`.dmg`/`.exe`/`.AppImage`) | - | none found |');
}

// Top 10 dist/assets/
const assetsDir = path.join(root, 'dist/assets');
const assets = topAssets(assetsDir, 10);
if (assets.length > 0) {
  lines.push('');
  lines.push('### Top 10 `dist/assets/` Files');
  lines.push('');
  lines.push('| File | Size |');
  lines.push('| --- | ---: |');
  for (const asset of assets) {
    lines.push(`| \`${asset.rel}\` | ${formatBytes(asset.size)} |`);
  }
}

if (warnings.length > 0) {
  lines.push('');
  lines.push('### Warnings');
  lines.push('');
  for (const w of warnings) {
    lines.push(`- ${w}`);
  }
}

const report = lines.join('\n') + '\n';
process.stdout.write(report);

if (process.env.GITHUB_STEP_SUMMARY) {
  fs.appendFileSync(process.env.GITHUB_STEP_SUMMARY, report, 'utf8');
}
