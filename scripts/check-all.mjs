import { execFileSync, spawnSync } from 'node:child_process';
import fs from 'node:fs';
import path from 'node:path';
import { fileURLToPath } from 'node:url';

const root = path.resolve(path.dirname(fileURLToPath(import.meta.url)), '..');

const failures = [];
let passed = 0;

function recordPass(name, detail = '') {
  passed += 1;
  console.log(`PASS: ${name}${detail ? ` (${detail})` : ''}`);
}

function recordFail(name, message) {
  failures.push({ name, message });
  console.error(`FAIL: ${name}`);
  if (message) {
    for (const line of message.trim().split('\n')) {
      console.error(`  ${line}`);
    }
  }
}

function gitLsFiles(args = []) {
  const out = execFileSync('git', ['ls-files', '-z', ...args], {
    cwd: root,
    encoding: 'utf8',
  });
  return out.split('\0').filter(Boolean);
}

// 1. TypeScript type-check
function checkTypeScript() {
  const cmd = process.platform === 'win32' ? 'npx.cmd' : 'npx';
  const result = spawnSync(cmd, ['tsc', '--noEmit', '-p', '.'], {
    cwd: root,
    encoding: 'utf8',
  });
  if (result.status === 0) {
    recordPass('TypeScript type-check');
  } else {
    const out = [result.stdout, result.stderr].filter(Boolean).join('\n');
    recordFail('TypeScript type-check', out || 'tsc exited with non-zero status');
  }
}

// 2. node --check on tracked JS/CJS/MJS files in electron/, cloud/, scripts/
function checkNodeSyntax() {
  const files = gitLsFiles(['--', 'electron', 'cloud', 'scripts']).filter(
    (f) => /\.(?:js|cjs|mjs)$/.test(f) && !f.includes('node_modules/') && fs.existsSync(path.join(root, f))
  );
  const syntaxErrors = [];
  for (const rel of files) {
    const full = path.join(root, rel);
    const result = spawnSync(process.execPath, ['--check', full], {
      cwd: root,
      encoding: 'utf8',
    });
    if (result.status !== 0) {
      const msg = (result.stderr || result.stdout || 'syntax error').trim();
      syntaxErrors.push(`${rel}: ${msg}`);
    }
  }
  if (syntaxErrors.length === 0) {
    recordPass('JavaScript syntax check', `${files.length} files`);
  } else {
    recordFail('JavaScript syntax check', syntaxErrors.join('\n'));
  }
}

// Strip JS/TS comments while preserving line numbers and string literals
function stripComments(source) {
  let out = '';
  let i = 0;
  const n = source.length;
  let state = 'code'; // code | line | block | single | double | template

  while (i < n) {
    const ch = source[i];
    const next = source[i + 1];

    if (state === 'code') {
      if (ch === '/' && next === '/') {
        state = 'line';
        out += '  ';
        i += 2;
      } else if (ch === '/' && next === '*') {
        state = 'block';
        out += '  ';
        i += 2;
      } else if (ch === "'") {
        state = 'single';
        out += ch;
        i += 1;
      } else if (ch === '"') {
        state = 'double';
        out += ch;
        i += 1;
      } else if (ch === '`') {
        state = 'template';
        out += ch;
        i += 1;
      } else {
        out += ch;
        i += 1;
      }
    } else if (state === 'line') {
      if (ch === '\n') {
        state = 'code';
        out += '\n';
      } else {
        out += ' ';
      }
      i += 1;
    } else if (state === 'block') {
      if (ch === '*' && next === '/') {
        state = 'code';
        out += '  ';
        i += 2;
      } else {
        out += ch === '\n' ? '\n' : ' ';
        i += 1;
      }
    } else if (state === 'single' || state === 'double' || state === 'template') {
      const quote = state === 'single' ? "'" : state === 'double' ? '"' : '`';
      if (ch === '\\' && i + 1 < n) {
        out += ch + next;
        i += 2;
      } else if (ch === quote) {
        state = 'code';
        out += ch;
        i += 1;
      } else {
        out += ch;
        i += 1;
      }
    }
  }
  return out;
}

// 3. Em-dash check on user-facing files in every file that can put words on the screen
function checkEmDashes() {
  const uiDir = path.join(root, 'frontend/src');
  const targets = [];
  const emDashExclude = new Set(['frontend/src/prosePunctuation.ts']);

  if (fs.existsSync(uiDir)) {
    for (const entry of fs.readdirSync(uiDir, { withFileTypes: true })) {
      const rel = path.join('frontend/src', entry.name).replace(/\\/g, '/');
      if (
        entry.isFile() &&
        /\.(?:ts|tsx)$/.test(entry.name) &&
        !entry.name.includes('.test.') &&
        !emDashExclude.has(rel)
      ) {
        targets.push(rel);
      }
    }
  }

  // Everything else that can put words on the screen: the desktop shell, the backend and the diagrams.
  const words = /^(?:electron\/.*\.cjs|backend\/bioez\/.*\.py|shared\/.*\.json|frontend\/index\.html|frontend\/src\/[^/]+\.css|frontend\/src\/diagrams\/.*\.(?:svg|json)|README\.md|docs\/.*\.md)$/;
  targets.push(...gitLsFiles().filter(rel => words.test(rel) && fs.existsSync(path.join(root, rel))));

  targets.sort();

  const hits = [];
  for (const rel of targets) {
    const content = fs.readFileSync(path.join(root, rel), 'utf8');
    const stripped = stripComments(content);
    const lines = stripped.split('\n');
    const rawLines = content.split('\n');
    for (let idx = 0; idx < lines.length; idx += 1) {
      if (lines[idx].includes('\u2014')) {
        hits.push(`${rel}:${idx + 1}: ${rawLines[idx].trim()}`);
      }
    }
  }

  if (hits.length === 0) {
    recordPass('Em-dash check', `${targets.length} files`);
  } else {
    recordFail(
      'Em-dash check',
      `Found em-dash (\u2014) in user-facing code (use a comma, colon, or hyphen instead):\n${hits.join('\n')}`
    );
  }
}

// 4. Secret-pattern check on tracked files
function checkSecrets() {
  const tracked = gitLsFiles();
  const patterns = [
    {
      label: 'literal token',
      regex: /\b(?:pat_|pk_|pbt_|sk-|npg_)[A-Za-z0-9_-]{10,}/g,
    },
    {
      label: 'credentialed Postgres URI',
      regex: /postgres(?:ql)?:\/\/[^:\s/'"`@]+:[^@\s'"`]+@[^\s'"`]+/gi,
    },
  ];

  const skipExt = /\.(?:png|jpg|jpeg|gif|webp|ico|icns|pdf|woff|woff2|ttf|otf|eot|zip|gz|wasm|bin|dmg|exe|AppImage)$/i;
  const skipFiles = new Set(['publik-app-token.txt']);
  const isTestFile = (rel) => /(?:^|\/)tests?\//.test(rel) || /(?:^|\/)test_[^/]+$/.test(rel) || /\.test\.[^/]+$/.test(rel);
  const isFakeToken = (sample) => /^(?:pat_|pk_|pbt_|sk-|npg_)(?:test|fake|dummy|example|placeholder)/i.test(sample);
  const maxBytes = 2 * 1024 * 1024;
  const hits = [];

  for (const rel of tracked) {
    if (skipExt.test(rel) || skipFiles.has(rel)) continue;
    const full = path.join(root, rel);
    if (!fs.existsSync(full)) continue;
    const stat = fs.statSync(full);
    if (!stat.isFile() || stat.size > maxBytes) continue;

    const buf = fs.readFileSync(full);
    if (buf.includes(0)) continue; // skip binary files
    const text = buf.toString('utf8');
    const lines = text.split('\n');

    for (let idx = 0; idx < lines.length; idx += 1) {
      const line = lines[idx];
      for (const { label, regex } of patterns) {
        regex.lastIndex = 0;
        const match = regex.exec(line);
        if (match) {
          const sample = match[0];
          if (label === 'literal token' && isTestFile(rel) && isFakeToken(sample)) {
            continue;
          }
          const masked = sample.slice(0, 6) + '***';
          hits.push(`${rel}:${idx + 1}: possible ${label} (${masked})`);
        }
      }
    }
  }

  if (hits.length === 0) {
    recordPass('Secret-pattern check', `${tracked.length} tracked files`);
  } else {
    recordFail('Secret-pattern check', hits.join('\n'));
  }
}

// 5. Python py_compile on server/app.py via scripts/python.mjs
function checkServerSyntax() {
  const serverApp = path.join(root, 'server/app.py');
  if (!fs.existsSync(serverApp)) {
    recordFail('Python syntax check (server/app.py)', 'server/app.py not found');
    return;
  }
  const venvPython = path.join(
    root,
    '.venv',
    process.platform === 'win32' ? 'Scripts/python.exe' : 'bin/python'
  );
  const result = fs.existsSync(venvPython)
    ? spawnSync(
        process.execPath,
        [path.join(root, 'scripts/python.mjs'), '-m', 'py_compile', 'server/app.py'],
        { cwd: root, encoding: 'utf8' }
      )
    : spawnSync(
        process.platform === 'win32' ? 'python' : 'python3',
        ['-m', 'py_compile', 'server/app.py'],
        { cwd: root, encoding: 'utf8' }
      );
  if (result.status === 0) {
    recordPass('Python syntax check (server/app.py)');
  } else {
    const out = [result.stdout, result.stderr].filter(Boolean).join('\n');
    recordFail('Python syntax check (server/app.py)', out || 'py_compile failed');
  }
}

checkTypeScript();
checkNodeSyntax();
checkEmDashes();
checkSecrets();
checkServerSyntax();

console.log('');
if (failures.length > 0) {
  console.error(`Checks failed: ${failures.length} failed, ${passed} passed.`);
  process.exit(1);
}
console.log(`All checks passed: ${passed} passed, 0 failed.`);
