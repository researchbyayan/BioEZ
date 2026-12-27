# Third-party sources

## chatbot-template

Architecture reference: https://github.com/IndrajeetPatil/chatbot-template
Reviewed commit: 8b5aa31392f98987814097ad2b1bd4e513b67c8e.
No license file was present in the reviewed repository. No source code or assets
from that repository are redistributed here. BioEZ independently implements
its documented React/FastAPI and Markdown/math architecture.

## Installed dependencies

Electron (MIT), React (MIT), FastAPI (MIT), KaTeX (MIT), and other
runtime dependencies retain their respective upstream licenses in distributions.
The Python bundle includes dependency metadata/licenses collected by PyInstaller.
Electron Builder includes Chromium/Electron license files with the application.

## Vitrio

Liquid-glass refraction at the composer and sidebar edges uses vitrio by Eamon Liu, MIT License.
Source: https://github.com/eamonliu/vitrio, commit 3fed16666d3f6b5a0c9657182199aeb72c510db1.
The repository's built `dist/vitrio.esm.js` (newer than the npm 0.1.2 release; it adds `attachTo`)
is vendored unmodified in `frontend/src/vendor/vitrio` with its LICENSE; the type declarations
file is renamed to sit beside it. Only a static decorative light layer is cloned and refracted;
chat content and credentials are never sampled.

## 3Dmol.js

3D model rendering uses the `3dmol` npm package (BSD-3-Clause), https://github.com/3dmol/3Dmol.js.
Its license is included in the generated JavaScript dependency license bundle.

## Drawing conventions

BioEZ's own code follows published conventions from these projects; no source code from
them is included:

- markdown-simplechem (MIT, Dmitry Shintyakov): plain-text arrow tokens (`<=>`, `->`, `hnu`).

## BodyParts3D (3D human anatomy models)

`human-body.glb` and `human-heart.glb` (built from `frontend/src/diagrams/models/` and hosted in
BioEZ's public Hugging Face assets repository for on-demand download on first open) are simplified
from BodyParts3D release 3.0 (2011-09-15), via the STL conversion at
https://github.com/Kevin-Mattheus-Moerman/BodyParts3D, by `scripts/build-anatomy-models.py`.
The hair on the human body is original to BioEZ (`scripts/add-male-hair.py`).
"BodyParts3D, © The Database Center for Life Science licensed under CC Attribution 4.0 International"
(https://dbarchive.biosciencedbc.jp/en/bodyparts3d/lic.html, licence updated 2025-02-27; it supersedes the older
CC BY-SA 2.1 Japan notice in the source files). Please cite: Mitsuhashi N. et al. BodyParts3D: 3D structure database
for anatomical concepts. Nucleic Acids Res. 2009;37:D782-5.

## BioEZ diagrams

The 3D cell models (`animal-cell.glb`, `plant-cell.glb`, `bacterium.glb`, built by
`scripts/build-cell-models.py`, hosted in BioEZ's public Hugging Face assets repository and downloaded
on first open) and the section diagrams in `frontend/src/diagrams/sections` are original BioEZ work
under BioEZ's MIT licence.

## HuBMAP Human Reference Atlas (3D organ models)

`organ-*.glb` and `human-body-female.glb` (built into `frontend/src/diagrams/models/`, hosted in
BioEZ's public Hugging Face assets repository, and downloaded on first open) are simplified and
smoothed (see `scripts/build-organ-models.py`, `scripts/build-breast-model.py` and
`scripts/build-female-body-model.py`) from the HuBMAP CCF 3D Reference Object Library v1.2
(https://hubmapconsortium.github.io/ccf/pages/ccf-3d-reference-library.html,
https://github.com/hubmapconsortium/ccf-releases), licensed under CC BY 4.0. Structures are merged across left/right
copies and sub-pieces, simplified and recoloured by tissue type. The mammary glands are v1.1 of the same library (https://cdn.humanatlas.io). In the female body the skin is
reshaped and the hair is original to BioEZ. Please cite: Börner K. et al. Human BioMolecular Atlas
Program (HuBMAP): 3D Human Reference Atlas construction and usage. Nature Methods (2025).

`human-skeleton.glb` (199 of the 206 bones, left and right separate) and `human-muscles.glb` (156 named
muscles) are built by `scripts/build-skeleton-model.py` and `scripts/build-muscle-model.py` from
BodyParts3D 4.0 (`isa_BP3D_4.0_obj_99.zip`), under the same CC BY 4.0 licence, and are downloaded on
first open from BioEZ's public Hugging Face assets repository.

## SPL Inner Ear Atlas (3D ear model)

`organ-ear.glb` (built by `scripts/build-ear-model.py`, hosted in BioEZ's public Hugging Face assets
repository, and downloaded on first open) is derived from the SPL Inner Ear Atlas,
release 2018-02, by Bartling, Jakab and Kikinis (German Cancer Research Center and the Surgical Planning Laboratory,
Brigham and Women's Hospital), Open Anatomy Project: https://www.openanatomy.org/atlas-pages/atlas-spl-inner-ear.html.
All or portions of this licensed product have been obtained under license from The Brigham and Women's Hospital, Inc.
and are subject to the 3D Slicer License, section B (`licenses/3d-slicer-license.txt`). For education only; not for
clinical use. Meshes are simplified and recoloured.

## whisper.cpp

Offline voice dictation uses `whisper-cli` compiled from whisper.cpp v1.9.6
(commit `96ec4d9823e9d0211944172da35f9f29134af990`), MIT License (`licenses/whisper.cpp-LICENSE.txt`).
Source: https://github.com/ggml-org/whisper.cpp.
The platform binary is hosted in BioEZ's public Hugging Face assets repository and downloaded on first
use of dictation.

## OpenAI Whisper (tiny.en)

Offline voice dictation uses the quantized OpenAI Whisper `tiny.en` model (`ggml-tiny.en-q5_1.bin`,
pinned at https://huggingface.co/ggerganov/whisper.cpp commit `5359861c739e955e79d9a303bcbc70fb988958b1`),
MIT License (`licenses/openai-whisper-LICENSE.txt`).
The model file is packaged alongside `whisper-cli` in BioEZ's public Hugging Face assets repository
and downloaded on first use of dictation.

## primer3 (oligotm and ntthal)

Primer melting-temperature and thermodynamic secondary-structure calculations use standalone `oligotm`
and `ntthal` command-line binaries built from primer3 v2.6.1, licensed under the GNU General Public
License, version 2 or later (`GPL-2.0-or-later`, `licenses/primer3-LICENSE.txt`).
Upstream source: https://github.com/primer3-org/primer3 (release tag `v2.6.1`).
BioEZ downloads these standalone executables on first use of primer analysis from BioEZ's public
Hugging Face assets repository and invokes them as separate processes. In accordance with GPLv2
Section 3, the complete corresponding machine-readable source code (`sources/primer3-v2.6.1.tar.gz`)
is hosted in the same public Hugging Face assets repository alongside the prebuilt binaries, and is
also available upstream at https://github.com/primer3-org/primer3/releases/tag/v2.6.1.
