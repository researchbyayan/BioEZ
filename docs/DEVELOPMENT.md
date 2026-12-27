# BioEZ

A local Electron workspace for biology questions. Bring your own API key for
OpenAI, Anthropic, Google Gemini, or an OpenAI-compatible endpoint. Answers combine
Markdown, LaTeX/`mhchem`, 3D anatomy and labelled diagrams, sequence/protein tools,
and built-in 2D drawings of common biological molecules.

## Run locally

Install Node.js 24 and Python 3.11 or 3.12 (matching your machine's architecture).
Then, from this directory:

```sh
npm ci
npm run setup
npm run dev
```

Open **Model & API → Chat model**, choose a provider, enter a model ID available to your
account and your API key, then **Save & connect**. Compatible endpoints use the
API base URL, e.g. `https://provider.example/v1` or a local
`http://127.0.0.1:11434/v1`. A nonempty placeholder key works for local providers
that ignore authentication. Each model must support text streaming and follow
structured JSON instructions; native tool-calling support is not required. Gemini biology requests additionally use JSON MIME mode and an answer schema.

`BIOEZ_PYTHON` can select a Python executable for initial setup. Development
uses `.venv`; packaged applications include their own Python runtime, Biopython,
`pint`, `molmass`, and the built-in molecule and diagram catalogs.
No external LaTeX installation or system-wide pip packages are required.

## What it does

- Explains biology with formatted equations (`\ce{}` via KaTeX/`mhchem`) and highlighted code.
- Serves 2D drawings of common biological molecules from a compact local catalog (`backend/bioez/molecules.json` and `backend/bioez/molecules.py`).
- Runs local sequence analysis and gene-map rendering with Biopython, plus unit conversion and molar-mass calculations with `pint` and `molmass`.
- Displays 3D anatomy models, labelled diagrams, and 3D PDB protein structures (3Dmol.js).
- Saves conversations and diagrams locally; copies answers and exports PNG.
- Uses a minimal black-and-green glass interface, stop generation, and Cmd/Ctrl+Enter to send.
- Lazy-loads math/code rendering and Vitrio refraction; shows the shell while the biology runtime starts.

BioEZ is a study tool, not medical advice. AI answers can be wrong, and a diagram
or formula does not prove an explanation is correct. Check important biology,
medical, and laboratory decisions against reliable sources.

## Local data and credentials

The backend binds only to an OS-assigned `127.0.0.1` port. Electron generates a
per-launch bearer token and keeps it in the main process; the isolated renderer
uses a small, allowlisted IPC interface. Provider requests run in Python, never in
the renderer. No telemetry or remote images/fonts are used.

`BIOEZ_SESSION_ONLY=1` explicitly disables credential persistence. Otherwise, API keys are saved in
`credentials.json` in BioEZ's data folder with owner-only permissions (0600); the OS keychain is not used,
so there are no keychain password prompts. If that file cannot be written, keys stay in memory and the app
shows a session-only warning. Keys are separate for each provider/compatible
endpoint. Select that provider/endpoint and save settings before using **Delete
saved key**. A failed operating-system deletion is reported explicitly.

SQLite history and generated diagrams live in Electron's user-data directory:

| Platform | Default location |
| --- | --- |
| macOS | `~/Library/Application Support/BioEZ/` |
| Windows | `%APPDATA%/BioEZ/` |
| Linux | `$XDG_CONFIG_HOME/BioEZ/` or `~/.config/BioEZ/` |

Application naming may use `bioez` in development. Conversation deletion removes
its messages and diagrams from the active database; OS backups remain outside the
app's control. Questions and the latest 24 history messages are sent to the chosen
provider. No provider key is included in saved settings or conversations.

## Build installers

Build **on the target operating system and architecture**, using matching Node and
Python installations:

```sh
npm run package
```

Outputs are in `release/`: macOS DMG or Windows NSIS installer.
`npm run package:dir` creates an unpacked app. `npm run bundle:backend` freezes the
Python service into `backend-dist/bioez-backend`; Electron Builder copies the
entire runtime into the application's resources. The macOS Intel build currently
requires macOS 14+ because of the bundled NumPy wheel.

The CI matrix builds Apple Silicon macOS, Intel macOS and x64 Windows
natively. Windows and Apple Silicon results are unverified until that CI
runs. A build on Intel macOS does not validate an Apple Silicon binary.

## Publishing an update

Installed copies update from normal (not pre-release) GitHub releases.

1. Set `version` in `package.json` (for example `0.1.3`) and commit.
2. Push a tag with exactly that version and no `v`: `git tag 0.1.3 && git push origin 0.1.3`.
   `v` tags start the signed release workflow instead.
3. The native build workflow builds all three targets, then its `publish` job creates the
   release with the installers, `SHA256SUMS.txt`, `latest.yml` and
   blockmaps. It stops if the tag and `package.json` version differ.

`electron/updater.cjs` checks at launch and every 6 hours and shows the update card at
most once every 7 days. Windows builds use electron-updater (download in the
background, install on restart). An unsigned Mac app cannot replace itself, so the Mac
build downloads the DMG to Downloads and opens it. Main-process packages are copied into
the app by `scripts/stage-app.mjs` (its `RUNTIME` list).

Unsigned local builds are suitable for development. Distribution signing and
Apple notarization require the owner's credentials. Configure Electron Builder's
standard `CSC_*`/Apple notarization environment for release distribution; don't
commit signing secrets.

## Checks


```sh
npm test
npm run test:backend
npm run build
npx playwright install chromium
npm run test:e2e
npm run bundle:backend
npm run smoke:backend
node scripts/smoke-electron.mjs
node scripts/smoke-electron.mjs --packaged
```

Backend tests use mocked provider streams and a temporary credential adapter;
they don't spend API credits or modify your Keychain. Browser tests use a mock
desktop bridge. Electron smoke tests use the real local service and a temporary
profile; packaged smoke tests also exercise the frozen Python runtime. On headless
Linux, run the Electron smoke under `xvfb-run -a` and install Electron's system
libraries. The CI workflow provides the native build/test entrypoints.

Live provider compatibility must be checked with **Save & connect** and a representative
biology question using your account. No provider credentials are bundled.

## Architecture and answer protocol

- `electron/`: application lifecycle, backend subprocess, narrow IPC, native export.
- `backend/bioez/`: FastAPI, provider adapters, Pydantic answer schemas, Biopython,
  `pint`, `molmass`, the built-in molecule catalog (`molecules.json` + `molecules.py`),
  secure credentials, and SQLite persistence.
- `frontend/src/`: React chat, structured answer blocks, KaTeX, 3D anatomy/protein viewers, and diagram export.
- `scripts/`: portable setup, freezing, development, and smoke checks.

`POST /chat` accepts `{ "text": "Show D-glucose and map the lac operon", "conversation_id": null }`.
Authenticated NDJSON events are `start`, `status`, `block`, and `done`. The desktop
bridge adds `error` and `finished` lifecycle events. Model output is an ordered
`{ "blocks": [...] }` object with `markdown`, `clarification`, `molecule`, `sequence`,
`rna_fold`, `gene_map`, `primers`, `protein`, and `diagram` variants. Molecule blocks
resolve against the built-in catalog in `backend/bioez/molecules.json` via
`backend/bioez/molecules.py`, and the backend assigns stable IDs and SVG geometry.
No model-authored HTML/SVG is accepted.

Complete blocks are validated before display. Progress streams while the model
composes JSON; raw JSON/token fragments are not shown as answer text. Invalid
formatting/biology triggers one repair request. If repair still fails, valid
neighboring blocks remain visible and affected blocks show an explicit error. Readable prose is retained when a provider ignores the answer format; malformed JSON is never dumped into chat. Wrapped JSON is normalized before validation, and Gemini thought parts are excluded from answer text.
Cancellation closes the upstream stream, preserves the user's question, and does
not save an incomplete assistant answer.

## Attribution

See [THIRD_PARTY_NOTICES.md](../THIRD_PARTY_NOTICES.md). The provided chatbot template was an architecture reference;
it had no license file at the reviewed commit, so none of its code/assets are
redistributed. BioEZ's original code is MIT-licensed.

### Optional gateways

See [gateway setup and comparison](GATEWAYS.md) for LiteLLM/Routerly presets,
model discovery, keyless loopback mode, transient-error handling, and a local-only
LiteLLM example. Gateways run separately and do not create free upstream access.

### Optional separate image API

In **Model & API → Image reader**, connect an image-understanding model using
its own provider, endpoint, model and key. This is optional: a multimodal chat
model can still handle images directly. Image generators are not image readers.

With a separate reader, images are sent to that service. Its text observations
and uncertainty are passed to the chat model, which produces the biology
answer and validated drawings. The original image and observations stay in local
history so follow-up questions do not require another image-reading request.
Text-only conversations use just the chat API. Each provider's usage limits apply.

Keys for the two roles are isolated, including when they use the same provider.
The Image reader's connection check sends a blank test image; acceptance checks
transport, not recognition accuracy. Disable the reader and remove its key from
its tab without affecting the chat connection. Removing it does not erase saved
observations; delete the conversation to remove its local image history.

Run `node scripts/smoke-dual-api.mjs` (or add `--packaged`) for the native UI
integration check with isolated local mock APIs. Real image-recognition accuracy
still requires testing the particular model connected by the user.


### Explicit command selection

The composer opens its slash menu at a slash token near the caret, including within
a sentence. Only an explicit menu-button activation selects a command. Typing,
pasting, Tab and Enter in the textarea do not select one. Existing plain question
suggestions remain independent.

`POST /chat` accepts an optional `command` field with one of the four registered
command names (without `/`), or `null`. The backend applies a command contract only
when this field names it; a raw slash prefix alone is ordinary input. Selected
commands are stored alongside user content so newly typed literal prefixes are not
mistaken for selected tags. Older saved conversations remain readable.

## Online backup service

`cloud/history` is a Neon Function, `bioezhistory`, in the same Neon project as ChemEZ's sign-in. It uses its own
schema (`bioez_backup`, created by `schema.sql`) and its own private bucket (`bioez`). Try changes on a separate Neon
branch first.

Every deployment must use the same `KEY_ENCRYPTION_SECRET`. The owner keeps it outside the repository, in
`~/.config/bioez/backup-key-secret`. With a different secret, saved API keys can no longer be read.

## Web version

`web/server.py` serves the same screens at `/bioez/` and gives each signed-in browser its own
backend with a temporary folder. `frontend/src/web/bridge.ts` replaces the Electron preload.
Nothing lasting is kept on the server: chats, study data and keys live in the online backup, so
`BIOEZ_CLOUD_HISTORY_URL` is required.

```sh
npm run dev:web                                    # http://127.0.0.1:4310/bioez/ with pretend accounts
python -m pytest web/tests -q                      # needs the backend requirements
```

`web/Dockerfile` and `render.yaml` describe the hosted copy. It must run as one process,
because open sessions are kept in memory. Set `BIOEZ_WEB_GOOGLE=1` only after the site's address
has been added to Neon Auth's trusted domains.
