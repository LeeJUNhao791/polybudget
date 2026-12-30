# PolyBudget

[English](README.md) · [简体中文](README.zh-CN.md)

[![CI](https://github.com/LeeJUNhao791/polybudget/actions/workflows/ci.yml/badge.svg?branch=main)](https://github.com/LeeJUNhao791/polybudget/actions/workflows/ci.yml)
[![Release](https://img.shields.io/github/v/release/LeeJUNhao791/polybudget)](https://github.com/LeeJUNhao791/polybudget/releases/latest)
[![MIT License](https://img.shields.io/badge/license-MIT-green)](LICENSE)

**Lighthouse for `.glb` 3D assets in CI**: catch draw-call explosions, 300 MB+ decoded texture VRAM bombs, and missing KTX2/Draco compression with **zero GPU** and **zero third-party dependencies**.

> Stable release [**v0.1.0**](https://github.com/LeeJUNhao791/polybudget/releases/tag/v0.1.0): zero-packaging Python 3.11+ stdlib layout (`python -B -m polybudget --version` prints `polybudget 0.1.0`).

![PolyBudget 15-second terminal demo auditing clean-chair.glb vs vram-bomb-chair.glb](docs/assets/polybudget-demo.gif)

![PolyBudget PASS vs FAIL audit comparison for clean-chair.glb and vram-bomb-chair.glb](docs/assets/polybudget-demo.svg)

*Synthetic illustrative examples: `examples/clean-chair.glb` scores **100/100 (Grade A, exit `0`)** with KTX2 BasisU and Draco compression, while `examples/vram-bomb-chair.glb` is only **0.11 MiB on disk** yet explodes to **341.33 MiB decoded GPU VRAM** across **48 draw calls**, scoring **40/100 (Grade F, exit `1`)** with quantified savings prescriptions.*

## 15-Second Quickstart

Requires **Python 3.11+** with **zero third-party dependencies** for the core CLI and test suite. Run directly from the repository root (no installation needed):

```sh
# 1. Generate synthetic clean & VRAM-bomb .glb examples (optional if already committed)
python -B examples/generate_examples.py

# 2. Audit clean asset against mobile-web preset (PASS -> Grade A, exit 0)
python -B -m polybudget check examples/clean-chair.glb --format markdown

# 3. Catch draw-call explosions & 341 MiB decoded VRAM bombs (FAIL -> Grade F, exit 1)
python -B -m polybudget check examples/vram-bomb-chair.glb --format markdown

# 4. Emit deterministic JSON + Markdown + zero-script HTML + SVG grade card
python -B -m polybudget check examples/clean-chair.glb --out demo-report

# 5. Run the standard-library unit test suite
python -B -m unittest discover -s tests -v
```

`--out <new_dir>` writes four deterministic artifacts (`report.json`, `report.md`, zero-script CSP-hardened `report.html`, and `budget-card.svg`) into a **brand-new** directory. If the target path already exists—including an **empty directory**—PolyBudget refuses to overwrite it (`E_OUTPUT_EXISTS`, exit `2`).

## Built-In Device Presets

| Preset | Max Triangles | Max Draw Calls | Max VRAM | Max Texture Dim | Max Disk | Mesh Comp Threshold | KTX2 Threshold |
|---|---|---|---|---|---|---|---|
| `mobile-web` *(default)* | `100,000` | `25` | `48.0 MiB` | `2048 px` | `15.0 MiB` | `> 10,000 tris` | `> 512 px` |
| `android-xr` | `75,000` | `15` | `32.0 MiB` | `2048 px` | `12.0 MiB` | `> 5,000 tris` | `> 512 px` |
| `ecommerce-viewer` | `250,000` | `40` | `96.0 MiB` | `2048 px` | `25.0 MiB` | `> 25,000 tris` | `> 1024 px` |
| `strict-60fps` | `30,000` | `8` | `16.0 MiB` | `1024 px` | `5.0 MiB` | `> 2,000 tris` | `> 256 px` |

Pass `--budget <custom.json>` to override any subset of preset fields (`max_triangles`, `max_draw_calls`, `max_texture_vram_mib`, `max_texture_dimension`, `max_file_size_mib`, `max_skin_joints`, `max_morph_targets`, `mesh_compression_threshold_tris`, `require_ktx2_above_px`, `strict_compression`).

## How It Works (Zero GPU)

| Module | Responsibility |
|---|---|
| `polybudget/glb_parser.py` | Safely parses `.glb` (magic `0x46546C67`, version 2, aligned JSON/BIN chunks, 256 MiB cap) and `.gltf` (strict local relative containment rejecting `../` escapes, absolute URIs, symlinks/junctions, and external schemes), rejecting duplicate JSON keys, BOMs, node cycles, and out-of-bounds `bufferView`/`accessor` slices. |
| `polybudget/texture_probe.py` | Probes **PNG** (`IHDR`), **JPEG** (`SOF0`..`SOF15`), **WebP** (`VP8X`/`VP8`/`VP8L`), and **KTX2** (`vkFormat`/`supercompressionScheme`/`levelCount`) headers without decoding full pixel buffers. Estimates decoded GPU `RGBA8888` + `1.33x` mipmap VRAM vs compressed BC/ASTC/BasisU VRAM, flagging `"small disk, huge GPU VRAM"` bombs (`TEXTURE_VRAM_BOMB`). |
| `polybudget/budget.py` | Evaluates geometry, draw calls, decoded VRAM, texture dimensions, disk payload, skin joints, morph targets, and `Draco`/`Meshopt`/`KTX2` compression; computes Lighthouse-style `0..100` score + `A`..`F` grade and quantified savings prescriptions. |
| `polybudget/report.py` & `polybudget/svg_card.py` | Emits deterministic `report.json`, `report.md`, zero-script CSP-hardened `report.html` (strict XSS escaping), and `budget-card.svg` (`PASS`/`FAIL` grade card with VRAM, Draw Call, and Triangle bars) with zero host path leaks. |

## CLI & Exit Codes

```text
python -B -m polybudget check <asset.glb|asset.gltf>
  [--preset mobile-web|android-xr|ecommerce-viewer|strict-60fps]
  [--budget FILE]
  [--fail-on-warning]
  [--format json|markdown]
  [--out NEW_DIR]
  [--svg NEW_SVG_PATH]
```

| Exit Code | Meaning |
|---|---|
| `0` | Asset passes all error-level budget checks (warnings allowed unless `--fail-on-warning` is set). |
| `1` | One or more budget limits failed (`--out` and `--svg` still write deterministic `FAIL` artifacts). |
| `2` | Invalid arguments (`E_ARGUMENT`), unsafe path/symlink/traversal (`E_UNSAFE_PATH`), malformed GLB/glTF (`E_INPUT_INVALID` / `E_JSON` / `E_SCHEMA`), I/O error (`E_READ_ERROR` / `E_IO`), or existing `--out`/`--svg` target (`E_OUTPUT_EXISTS`). |

## GitHub Action (`action.yml`) & Self-Contained Skill (`skills/polybudget`)

Gate 3D assets directly in pull requests using the composite GitHub Action:

```yaml
- uses: actions/checkout@v4
- uses: LeeJUNhao791/polybudget@v0.1.0
  with:
    target_asset: examples/clean-chair.glb
    preset: mobile-web
    out_dir: polybudget-report
```

PolyBudget also includes a self-contained portable agent skill at [skills/polybudget/SKILL.md](skills/polybudget/SKILL.md).

## Optional Read-Only MCP Adapter (`server.py`)

For MCP clients, an optional decoupled adapter in [server.py](server.py) (with pinned dependencies in [requirements-mcp.txt](requirements-mcp.txt)) exposes a single strictly read-only tool:

- `polybudget_audit(asset_path: str, preset: str = "mobile-web")` — annotated with `read_only_hint=True` and `open_world_hint=False`.
- Never modifies assets, never writes files, never launches a GPU, and never performs network requests.

```sh
pip install -r requirements-mcp.txt
python server.py
```

## Honest Scope & Limits

- **Static inspection only**: PolyBudget reads binary GLB chunks, glTF JSON metadata, and image headers; it does not launch a GPU, rasterize frames, or compile shaders.
- **Estimated VRAM model**: Uncompressed textures (PNG/JPEG/WebP) assume standard GPU `RGBA8888` upload with `1.333x` (`4/3`) mipmap chain; KTX2 BasisU estimates `0.5 B/px` (BasisLZ/ETC1S) or `1.0 B/px` (UASTC/BC7/ASTC4x4). Runtime engines with custom mip settings or uncompressed fallbacks may differ.
- **Compressed geometry counts**: For `KHR_draco_mesh_compression` / `EXT_meshopt_compression` primitives, triangle/vertex counts come from declared glTF accessors without decompressing vertex buffers.
- **Zero host path leaks**: Reports retain only the asset filename, contained relative POSIX texture URIs, and a deterministic `asset_sha256` fingerprint.

## Contributing, Security & License

See [CHANGELOG.md](CHANGELOG.md), [CONTRIBUTING.md](CONTRIBUTING.md), [SECURITY.md](SECURITY.md), and [CODE_OF_CONDUCT.md](CODE_OF_CONDUCT.md). Licensed under the [MIT License](LICENSE).
