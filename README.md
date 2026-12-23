<div align="center">

<img src="assets/icon.png" alt="BioEZ" width="120">

<h1>BioEZ</h1>

<p>A desktop AI biology tutor with 3D anatomy, checked structures and study tools.</p>

<a href="https://github.com/researchbyayan/BioEZ/releases"><img src="assets/readme-button-releases.svg" width="138" height="34" alt="Open releases"></a>
&nbsp;
<a href="#see-it-in-action"><img src="assets/readme-button-features.svg" width="138" height="34" alt="See features"></a>
&nbsp;
<a href="#connect-a-model"><img src="assets/readme-button-start.svg" width="138" height="34" alt="Get started"></a>

<br><br>

<img src="https://img.shields.io/badge/platform-macOS%20%7C%20Windows%20%7C%20Linux-a15ccd" alt="Platforms: macOS, Windows, Linux">
<img src="https://img.shields.io/badge/python-3.11-3776ab?logo=python&logoColor=white" alt="Python 3.11">
<img src="https://img.shields.io/badge/electron-45-47848f?logo=electron&logoColor=white" alt="Electron 45">
<a href="LICENSE"><img src="https://img.shields.io/badge/license-MIT-4c1" alt="License: MIT"></a>

</div>

## Download

> **BioEZ has no public release yet.** Installers for macOS, Windows and Linux will appear on the [releases page](https://github.com/researchbyayan/BioEZ/releases). Until then, [build it from source](#build-from-source).

Planned installers: Mac with Apple Silicon or Intel (macOS 14+), Windows 10 or 11 (x64) and 64-bit Linux. They will include the biology runtime, so you will not need Python, Node.js or a local language model. [Follow release progress](docs/RELEASE_PROGRESS.md).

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
| **DNA, RNA or primers** | Sequence analysis, RNA folding, gene maps and primer checks. |
| **A molecule or reaction** | A validated 2D drawing with its name and formula, and a 3D view when available. |
| **A mechanism** | Ordered steps with bond changes, lone pairs and curved arrows. |
| **An image explanation** | An attached, pasted or dropped image read by a capable model or a separate image reader. |

Choose **Quick answer**, **Explain** or **Mechanism** for the amount of detail you need. Your study level (high school, university or graduate) lives in Settings.

### Study

- **Practice.** Flashcards and quizzes made from a topic or one of your chats. Flashcards come back when you are due to review them. Diagram Quiz asks you to click structures on the built-in models and drawings.
- **Guide me.** Works through a question step by step, with hints before the answer.
- **Progress.** Shows how you are doing in each topic, with recent results counting more.

### What makes the answers useful

- **70 built-in diagrams.** 30 3D models and 40 labelled drawings of the human body, animals, plants, fungi, microbes and cells, all available offline.
- **Expandable 3D models.** Slide **Expand** to pull a model apart until every piece is laid out flat. The whole body separates into its systems, then into 381 named parts.
- **Calculated, not guessed.** Sequence results come from Biopython, RNA folding from ViennaRNA and primer checks from Primer3. Gene and protein records come from NCBI, UniProt and the Protein Data Bank.
- **Checked structures.** RDKit validates supported molecules, formulas, charge and stereochemistry before they are drawn.
- **Sources you can open.** The References panel resolves cited papers to DOI links through Crossref.
- **A real workspace.** Chats name themselves, can be searched and sorted into folders, and each account has its own chats and study data.

## Connect a model

Open **Settings → Model & API**. What you see depends on how you signed in:

- **Google or email:** sign in to OpenRouter, connect your own key for Google Gemini, OpenAI, Anthropic, NVIDIA, GitHub Models or an OpenAI-compatible endpoint, or use a local Ollama model.
- **Publik:** answers use your Publik plan, with no API key. This needs a build with Publik set up.

Google and email accounts also work in ChemEZ. Model availability, image support, pricing and quotas depend on the provider.

With your own key, you can also set up a separate **Image reader**. It observes the image and passes that observation to your chat model.

```text
Show me the chambers of the heart and trace the path of blood.

Show the structure of human hemoglobin and explain how it carries oxygen.

Translate this DNA into protein: ATGGCCAAATTTGGGTAA
```

Type `/` while writing a question, then **click** a command in the menu to activate it. Commands include comparison, step-by-step work, practice, lab questions, calculations, nomenclature, synthesis and spectra.

## Your data

Chats, study data, attached images and preferences are saved on your device. When you are signed in, BioEZ also backs up your chats, study data, profile, AI service and API keys to its online service on Neon, so they follow your account to another computer. Your selected AI provider receives the question and relevant context. Images go to the configured chat model or image reader. Looking up genes, proteins, compounds and references sends the search term to the matching public database.

API credentials are stored in a private local file, or kept only for the session when session-only mode is enabled. Local credential storage is **not an encrypted vault**. In the online backup, keys are encrypted before they are stored. Read [data handling](docs/PRIVACY.md) and [backup and recovery](docs/RECOVERY.md).

> BioEZ is a study tool, not medical advice. AI answers can be wrong, and a valid drawing does not prove an explanation is correct. Check important biology, medical and laboratory decisions against reliable sources.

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

BioEZ uses Electron, React, FastAPI, RDKit, Biopython, ViennaRNA, Primer3, Three.js, 3Dmol.js, KaTeX, ts-fsrs, Vitrio and other open-source work. The 3D anatomy is adapted from BodyParts3D (CC BY 4.0), the HuBMAP Human Reference Atlas (CC BY 4.0) and the SPL Inner Ear Atlas (3D Slicer License). Bundled software, incorporated datasets, and research references are identified separately in **Settings → About → Credits & licenses**, the [attribution registry](release-config/attributions.json), and [third-party notices](THIRD_PARTY_NOTICES.md).

BioEZ's original code is [MIT-licensed](LICENSE). Third-party components and datasets keep their own licenses.

<div align="center">

Built by [Mohammed Ayan Mahmood](https://github.com/researchbyayan) &nbsp;·&nbsp; [Report an issue](https://github.com/researchbyayan/BioEZ/issues)

</div>
