<div align="center">

<picture><source media="(min-width: 1px)" srcset="docs/images/listing-hero.png"><img src="docs/images/publik-listing.png" alt="BioEZ showing a 3D human heart with its parts listed beside it" width="100%"></picture>

<h1>BioEZ</h1>

<p>A desktop AI biology tutor with 3D anatomy, sequence tools, built-in molecule drawings and study tools.</p>

<a href="https://github.com/researchbyayan/BioEZ/releases"><img src="assets/readme-button-releases.svg" width="138" height="34" alt="Open releases"></a>
&nbsp;
<a href="#see-it-in-action"><img src="assets/readme-button-features.svg" width="138" height="34" alt="See features"></a>
&nbsp;
<a href="#connect-a-model"><img src="assets/readme-button-start.svg" width="138" height="34" alt="Get started"></a>

<br><br>

<img src="https://img.shields.io/badge/platform-macOS%20%7C%20Windows-a15ccd" alt="Platforms: macOS, Windows">
<img src="https://img.shields.io/badge/python-3.11-3776ab?logo=python&logoColor=white" alt="Python 3.11">
<img src="https://img.shields.io/badge/electron-45-47848f?logo=electron&logoColor=white" alt="Electron 45">
<a href="LICENSE"><img src="https://img.shields.io/badge/license-MIT-4c1" alt="License: MIT"></a>

</div>

## Use it in your browser

Open **[BioEZ on the web](https://labezhq.onrender.com/bioez/)** and sign in. There is nothing to install. The desktop app adds offline dictation and local models.

## Download

> **BioEZ 0.1.4 is out**, the first public release, as an unsigned build. It passed the automated tests on Mac (Apple Silicon and Intel) and Windows. [Read the release notes](https://github.com/researchbyayan/BioEZ/releases/tag/0.1.4).

| Platform | Requirement | Direct download |
| :--- | :--- | :--- |
| **Mac, Apple Silicon** | macOS 14+ | [Download DMG](https://github.com/researchbyayan/BioEZ/releases/download/0.1.4/BioEZ-0.1.4-mac-arm64.dmg) |
| **Mac, Intel** | macOS 14+ | [Download DMG](https://github.com/researchbyayan/BioEZ/releases/download/0.1.4/BioEZ-0.1.4-mac-x64.dmg) |
| **Windows** | Windows 10 or 11 (x64) | [Download setup](https://github.com/researchbyayan/BioEZ/releases/download/0.1.4/BioEZ-0.1.4-win-x64.exe) |

You do not need Python, Node.js or a local language model. BioEZ is unsigned, so macOS and Windows show a warning the first time. Follow the one-time opening steps in the [release notes](https://github.com/researchbyayan/BioEZ/releases/tag/0.1.4), and verify downloads with the [SHA256 checksums](https://github.com/researchbyayan/BioEZ/releases/download/0.1.4/SHA256SUMS.txt).

BioEZ is part of [LabEZ](https://labezhq.github.io/), with its chemistry sibling [ChemEZ](https://github.com/researchbyayan/ChemEZ).

## See it in action

<div align="center">
  <a href="docs/images/skeleton-explorer.png"><img src="docs/images/skeleton-explorer.png" width="100%" alt="The BioEZ 3D human skeleton with the sacrum highlighted, a short description of it, and a searchable list of 202 parts."></a>
  <br>
  <sub>Click any part of a 3D model to zoom in, read about it, hide it or show it alone.</sub>
</div>

<br>

<div align="center">
  <a href="docs/images/study-diagram-quiz.png"><img src="docs/images/study-diagram-quiz.png" width="100%" alt="A diagram quiz in the Study window asking the learner to click the liver on a 3D human body."></a>
  <br>
  <sub>Diagram quizzes ask you to find a structure by clicking it.</sub>
</div>

<br>

| Ask for... | BioEZ shows... |
| :--- | :--- |
| **Anatomy or a cell** | A built-in 3D model or labelled section you can explore part by part. |
| **A protein** | Facts from UniProt and an interactive 3D structure from the Protein Data Bank. |
| **DNA or RNA** | Sequence analysis and gene maps. |
| **A biological molecule** | A built-in 2D drawing of common biology molecules with name and formula, plus formatted `\ce{}` formulas and equations in prose. |
| **An image explanation** | An attached, pasted or dropped image read by a capable model or a separate image reader. |

Choose **Quick answer** or **Explain** for the amount of detail you need. Your study level (high school, university or graduate) lives in Settings.

### Study

- **Practice.** Flashcards and quizzes made from a topic or one of your chats. Flashcards come back when you are due to review them. Diagram Quiz asks you to click structures on the built-in models and drawings.
- **Guide me.** Works through a question step by step, with hints before the answer.
- **Progress.** Shows how you are doing in each topic, with recent results counting more.

### What makes the answers useful

- **72 built-in diagrams.** 32 3D models and 40 labelled drawings of the human body, animals, plants, fungi, microbes and cells, all available offline.
- **Expandable 3D models.** Slide **Expand** to pull a model apart until every piece is laid out flat. The whole body separates into its systems, then into 381 named parts.
- **Calculated, not guessed.** Sequence results come from Biopython. Gene and protein records come from NCBI, UniProt and the Protein Data Bank.
- **Built-in molecule drawings and chemistry notation.** Common biological molecules render from a local 2D catalog, and equations or formulas use formatted `\ce{}` notation in prose. Unit conversions and molar masses run offline with pint and molmass.
- **Sources you can open.** The References panel resolves cited papers to DOI links through Crossref.
- **A real workspace.** Chats name themselves, can be searched and sorted into folders, and each account has its own chats and study data.

## Connect a model

Open **Settings → Model & API**. What you see depends on how you signed in:

- **Google or email:** sign in to OpenRouter, connect your own key for Google Gemini, OpenAI, Anthropic, NVIDIA, GitHub Models or an OpenAI-compatible endpoint, or use a local Ollama model.
- **Publik:** answers use your Publik plan, with no API key.

Google and email accounts also work in ChemEZ. Model availability, image support, pricing and quotas depend on the provider.

With your own key, you can also set up a separate **Image reader**. It observes the image and passes that observation to your chat model.

```text
Show me the chambers of the heart and trace the path of blood.

Show the structure of human hemoglobin and explain how it carries oxygen.

Translate this DNA into protein: ATGGCCAAATTTGGGTAA
```

Type `/` while writing a question, then **click** a command in the menu to activate it. Commands include comparison, step-by-step work, practice and calculations.

## Integrations

BioEZ checks what it can against real tools and databases, instead of trusting the AI's memory.

| Integration | What it does in BioEZ | How it connects |
| :--- | :--- | :--- |
| **AI services** | Write the answers | Native adapters for OpenAI, Anthropic, Google Gemini and any OpenAI-compatible API, including OpenRouter, NVIDIA, GitHub Models and Publik. Ollama runs locally in the desktop app. |
| **OpenRouter sign-in** | Connects a model with no key to copy | OAuth with PKCE |
| **UniProt** | Protein facts and accessions | REST API |
| **Protein Data Bank** | 3D protein structures, drawn with 3Dmol.js | RCSB data and file APIs |
| **NCBI** | GenBank DNA and RNA records, by accession number | E-utilities |
| **Crossref** | Turns cited papers into DOI links | REST API |
| **Biopython** | Translation, GC content and other sequence results | Runs inside BioEZ |
| **pint and molmass** | Unit conversions and molar masses | Run inside BioEZ |
| **Hugging Face** | Hosts the 3D anatomy models | Downloaded when needed. The desktop app verifies each file with SHA-256. |
| **Neon** | Google and email sign-in, and the online backup | Neon Auth and Postgres. API keys are encrypted with AES-256-GCM. |
| **Publik** | Sign-in with AI included, and bug reports | Publik API |

### How an answer is made

1. The app sends your question to its own FastAPI backend. On the desktop this runs on your computer. On the web, each signed-in browser gets its own temporary copy on the server.
2. The backend adds your study level and answer style, then streams from your chosen model. If you set up an image reader, it describes any pictures first.
3. The model replies with structured JSON blocks, such as text, a diagram, a sequence or a protein, instead of a finished page.
4. Each block is checked. Sequences are recalculated with Biopython, records are looked up in the databases above, and diagrams must match one BioEZ has.
5. If a block fails, BioEZ sends the problem back to the model for a limited number of repairs. Anything still broken is left out.

If a model is busy or gone, BioEZ moves on to the next one that works. For the code, start with [`providers.py`](backend/bioez/providers.py), [`app.py`](backend/bioez/app.py), [`bio_tools.py`](backend/bioez/bio_tools.py) and [`web/`](web).

## Your data

Chats, study data, attached images and preferences are saved on your device. When you are signed in, BioEZ also backs up your chats, study data, profile, AI service and API keys to its online service on Neon, so they follow your account to another computer. Your selected AI provider receives the question and relevant context. Images go to the configured chat model or image reader. Looking up genes, proteins and references sends the search term to the matching public database.

API credentials are stored in a private local file, or kept only for the session when session-only mode is enabled. Local credential storage is **not an encrypted vault**. In the online backup, keys are encrypted before they are stored. Read [data handling](docs/PRIVACY.md) and [backup and recovery](docs/RECOVERY.md).

> BioEZ is a study tool, not medical advice. AI answers can be wrong, and a diagram or formula does not prove an explanation is correct. Check important biology, medical and laboratory decisions against reliable sources.

## Build from source

Use **Node.js 24** and **Python 3.11** for the release toolchain on your target operating system and architecture.

```sh
git clone https://github.com/researchbyayan/BioEZ.git
cd BioEZ
npm ci
npm run setup
npm run dev
```

To package locally on that same operating system and architecture:

```sh
npm run package
```

Local packages can be unsigned. The public release requires signed installers, macOS notarization, native packaged tests, and clean-machine checks. See the [development guide](docs/DEVELOPMENT.md), [release status](docs/RELEASE_PROGRESS.md), and [signing prerequisites](docs/RELEASE_SIGNING.md).

## Credits and license

BioEZ uses Electron, React, FastAPI, Biopython, Three.js, 3Dmol.js, KaTeX, ts-fsrs, Vitrio and other open-source work. The 3D anatomy is adapted from BodyParts3D (CC BY 4.0), the HuBMAP Human Reference Atlas (CC BY 4.0) and the SPL Inner Ear Atlas (3D Slicer License). Bundled software, incorporated datasets, and research references are identified separately in **Settings → About → Credits & licenses**, the [attribution registry](release-config/attributions.json), and [third-party notices](THIRD_PARTY_NOTICES.md).

BioEZ's original code is [MIT-licensed](LICENSE). Third-party components and datasets keep their own licenses.

<div align="center">

Built by [Mohammed Ayan Mahmood](https://github.com/researchbyayan) &nbsp;·&nbsp; [Report an issue](https://github.com/researchbyayan/BioEZ/issues)

</div>
