---
license: other
tags:
  - biology
  - education
  - bioez
---

# BioEZ On-Demand Assets

This public Hugging Face model repository hosts verified, on-demand assets downloaded by the [BioEZ](https://github.com/researchbyayan/BioEZ) desktop application when a user first opens a 3D diagram, enables offline voice dictation, or runs local primer thermodynamics.

Hosting these assets here keeps BioEZ desktop installers small while pinning every file by SHA-256 checksum and commit revision in BioEZ's `shared/hf-assets-manifest.json`.

## What Is Hosted

- `models/<id>.glb`: 33 interactive 3D anatomy, organ, and cell models (downloaded individually on first open).
- `dictation/<target>/<sha256>.tar.gz`: self-contained offline voice dictation archives containing `whisper-cli` (or `whisper-cli.exe`), `ggml-tiny.en-q5_1.bin`, and their MIT license texts.
- `tools/primer3/<target>/<sha256>.tar.gz`: standalone `oligotm` and `ntthal` command-line binaries compiled from primer3 v2.6.1, plus `primer3-LICENSE.txt` (GPLv2).
- `sources/primer3-v2.6.1.tar.gz`: complete corresponding machine-readable source code for primer3 v2.6.1 (provided in this same repository per GPLv2 Section 3).
- `licenses/`: verbatim license texts for hosted third-party components (`3d-slicer-license.txt`, `whisper.cpp-LICENSE.txt`, `openai-whisper-LICENSE.txt`, `primer3-LICENSE.txt`).

Supported platform targets are `mac-arm64`, `mac-x64`, `windows-x64`, and `linux-x64`.

## Retention Policy

Previously published content-addressed archives (`dictation/<target>/<sha256>.tar.gz` and `tools/primer3/<target>/<sha256>.tar.gz`) are retained in this repository so older BioEZ desktop versions continue working without breakage.

## Deliberate Omissions

ViennaRNA (`RNAfold`) is intentionally not hosted or redistributed here. Its upstream `COPYING` license states: *"Permission is granted for research, educational, and commercial use and modification so long as 1) the package and any derived works are not redistributed for any fee, other than media costs, 2) proper credit is given to the authors and the Institute for Theoretical Chemistry of the University of Vienna. If you want to include this software in a commercial product, please contact the authors."* Because redistribution alongside a product with paid plans requires separate author permission, prebuilt `RNAfold` binaries are omitted.

## Licenses and Citations

| Hosted Item | Files | License | Upstream Source and Citation |
| --- | --- | --- | --- |
| BodyParts3D | `models/human-body.glb`, `models/human-heart.glb`, `models/human-skeleton.glb`, `models/human-muscles.glb` | CC BY 4.0 | (c) The Database Center for Life Science. Simplified from BodyParts3D 3.0 and 4.0 (https://dbarchive.biosciencedbc.jp/en/bodyparts3d/lic.html). Cite: Mitsuhashi N. et al. BodyParts3D: 3D structure database for anatomical concepts. *Nucleic Acids Res.* 2009;37:D782-5. |
| HuBMAP Human Reference Atlas | `models/human-body-female.glb`, `models/organ-*.glb` (except `organ-ear.glb`) | CC BY 4.0 | CCF 3D Reference Object Library v1.2 (v1.1 for mammary glands), simplified and smoothed for BioEZ (https://hubmapconsortium.github.io/ccf/pages/ccf-3d-reference-library.html). Cite: Börner K. et al. Human BioMolecular Atlas Program (HuBMAP): 3D Human Reference Atlas construction and usage. *Nature Methods* (2025). |
| SPL Inner Ear Atlas | `models/organ-ear.glb` | 3D Slicer License, Section B (`licenses/3d-slicer-license.txt`) | Release 2018-02 by Bartling, Jakab and Kikinis (Open Anatomy Project, https://www.openanatomy.org/atlas-pages/atlas-spl-inner-ear.html). Licensed from The Brigham and Women's Hospital, Inc. Simplified and recoloured. For education only; not for clinical use. |
| BioEZ 3D Cell Models | `models/animal-cell.glb`, `models/plant-cell.glb`, `models/bacterium.glb` | MIT | Original BioEZ work (https://github.com/researchbyayan/BioEZ). |
| whisper.cpp | `whisper-cli` / `whisper-cli.exe` in `dictation/<target>/*.tar.gz` | MIT (`licenses/whisper.cpp-LICENSE.txt`) | Pinned release `v1.9.6`, commit `96ec4d9823e9d0211944172da35f9f29134af990` (https://github.com/ggml-org/whisper.cpp). |
| OpenAI Whisper (`tiny.en`) | `ggml-tiny.en-q5_1.bin` in `dictation/<target>/*.tar.gz` | MIT (`licenses/openai-whisper-LICENSE.txt`) | Quantized model from https://huggingface.co/ggerganov/whisper.cpp pinned at commit `5359861c739e955e79d9a303bcbc70fb988958b1` (SHA-256 `c77c5766f1cef09b6b7d47f21b546cbddd4157886b3b5d6d4f709e91e66c7c2b`). |
| primer3 (`oligotm` and `ntthal`) | `oligotm`, `ntthal` in `tools/primer3/<target>/*.tar.gz` and `sources/primer3-v2.6.1.tar.gz` | GPL-2.0-or-later (`licenses/primer3-LICENSE.txt`) | Pinned release `v2.6.1` (https://github.com/primer3-org/primer3/releases/tag/v2.6.1). Complete corresponding source code is hosted in this repository at `sources/primer3-v2.6.1.tar.gz`. Cite: Rozen S. and Skaletsky H.J. (2000), *Methods Mol. Biol.* 132:365-386; Untergasser A. et al., *Nucleic Acids Res.* 2012;40(15):e115. |

## SPL Inner Ear Atlas Notice (3D Slicer License, Section B)

All or portions of `models/organ-ear.glb` have been obtained under license from The Brigham and Women's Hospital, Inc. and are subject to the terms and conditions of the 3D Slicer Contribution and Software License Agreement, Part B (`licenses/3d-slicer-license.txt`). The model is provided for educational and research purposes only and is not intended for clinical use.

## primer3 Source Availability Notice (GPLv2 Section 3)

The `oligotm` and `ntthal` executables in `tools/primer3/<target>/` are distributed under the GNU General Public License, version 2 or later (`licenses/primer3-LICENSE.txt`). The complete corresponding machine-readable source code for primer3 v2.6.1 is hosted in this same repository at `sources/primer3-v2.6.1.tar.gz` and is also available upstream at https://github.com/primer3-org/primer3/releases/tag/v2.6.1.
