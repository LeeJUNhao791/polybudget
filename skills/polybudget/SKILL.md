---
name: polybudget
description: Audit .glb and .gltf 3D assets offline for draw-call explosions, decoded texture GPU VRAM bombs, and missing KTX2 or Draco compression using Python 3.11+ standard library only.
---

# PolyBudget

Run `polybudget` in CI or local preflight checks before publishing `.glb` or `.gltf` 3D assets.
The core CLI uses Python 3.11+ standard library only, requires zero GPU and zero third-party packages,
and inspects only binary chunks, glTF metadata, and image headers without executing shaders or scripts.

1. Read [preset thresholds and metric formulas](references/presets.md) to pick the right target device budget.
2. Run a budget check on a `.glb` or `.gltf` asset from the repository root:

```text
python -B -m polybudget check <asset.glb> --preset mobile-web --format markdown
```

3. Use `--out <new-dir>` to emit deterministic `report.json`, `report.md`, zero-script
   CSP-hardened `report.html`, and `budget-card.svg` into a brand-new directory.
   Existing targets (including empty directories) are refused with exit code 2 (`E_OUTPUT_EXISTS`).
4. Add `--svg <new-card.svg>` to write only the Lighthouse-style grade card (`A`..`F`, `0..100`)
   to a new file path, or `--budget <budget.json>` to override individual preset limits.
5. Add `--fail-on-warning` to promote missing KTX2/Draco compression or VRAM bomb warnings to exit code 1.
6. Review [the skill license](LICENSE) for distribution terms.

A passing report establishes only that static glTF/GLB metadata and texture header estimates fall
within the configured budget; actual runtime GPU performance also depends on shaders, lighting, and scene batching.
