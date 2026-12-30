# Changelog

## v0.1.0 — 2026-12-30

First stable SemVer release promoted from `v0.1.0-preview.2`, preserving the zero-packaging Python 3.11+ standard-library repository layout.

- Promoted runtime version to stable `0.1.0` in `polybudget/__init__.py` (`python -B -m polybudget --version` prints `polybudget 0.1.0`, JSON `tool_version` emits `"0.1.0"`).
- Updated `README.md` and `README.zh-CN.md` release badges (`/releases/latest`), stable `v0.1.0` notes, and composite GitHub Action snippet (`LeeJUNhao791/polybudget@v0.1.0`) with exact 116/116 bilingual line parity.
- Added end-to-end CLI `--version` and JSON `tool_version` assertions in `tests/test_cli_report_and_mcp.py`.

## v0.1.0-preview.2 — 2026-12-08

- Validate every node as a disjoint strict forest before expanding the active scene, including unused nodes and assets without meshes. Reject cycles, repeated children, multiple parents, invalid child/mesh references, and invalid or repeated roots in every scene.
- Bound validation of unused hierarchies without recursive expansion: unused exponential DAGs are rejected promptly, while a deep valid unused tree and a root reused across separate scenes remain supported. Active-scene expansion and resource counting keep their existing scope.
- Add regression coverage for those invalid structures and valid boundaries, including a five-second CLI deadline for the unused-DAG case.
- Embed the existing 15-second terminal demo GIF in the English and Chinese READMEs.

## v0.1.0-preview.1 — 2026-12-03

Initial source preview of **PolyBudget**, a zero-GPU, zero-dependency Python 3.11+ standard-library CI auditor for `.glb` and `.gltf` 3D assets.

- **Safe Binary & Path-Contained Parser (`polybudget/glb_parser.py`)**: Parse GLB 2.0 chunks (`glTF` magic, version 2, aligned JSON/BIN chunks, 256 MiB cap) and `.gltf` packages with strict local relative path containment (`../` traversal, absolute URI, symlink/reparse point, and external URI scheme rejection), duplicate JSON key rejection, and `bufferView`/`accessor`/node-cycle bounds checks.
- **Zero-GPU Texture VRAM Probe (`polybudget/texture_probe.py`)**: Inspect PNG (`IHDR`), JPEG (`SOF0`..`SOF15`), WebP (`VP8X`/`VP8`/`VP8L`), and KTX2 (`vkFormat`/`supercompressionScheme`/`levelCount`) headers without full pixel decompression; estimate decoded GPU `RGBA8888` + mipmap VRAM vs KTX2 BasisU/BC/ASTC VRAM and flag `TEXTURE_VRAM_BOMB` amplification hazards.
- **Presets, Lighthouse Scoring & Prescriptions (`polybudget/presets.py`, `polybudget/budget.py`)**: Evaluate `mobile-web`, `android-xr`, `ecommerce-viewer`, `strict-60fps`, and `--budget` JSON overrides across triangles, draw calls, decoded VRAM, texture dimensions, disk payload, skin joints, morph targets, and Draco/Meshopt/KTX2 compression; emit `0..100` score, `A`..`F` grade, and quantified savings prescriptions.
- **Deterministic Reports & Non-Overwriting `--out` (`polybudget/report.py`, `polybudget/svg_card.py`)**: Emit `report.json`, `report.md`, zero-script CSP-hardened `report.html`, and `budget-card.svg` (`--out <new_dir>` or `--svg <new_file>`), refusing existing paths including empty directories (`E_OUTPUT_EXISTS`, exit `2`) with zero host path leaks.
- **Ecosystem Integrations**: Add composite GitHub Action (`action.yml`), decoupled read-only MCP adapter (`server.py` + `requirements-mcp.txt` pinned to `mcp==2.3.0`), self-contained `skills/polybudget/SKILL.md`, synthetic fixture generator (`examples/generate_examples.py`), and stdlib `unittest` suite.
