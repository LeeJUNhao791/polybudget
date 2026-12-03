# PolyBudget Presets and Metric Formulas

## Built-In Device Presets

| Preset | Max Tris | Max Draw Calls | Max VRAM (MiB) | Max Dim (px) | Max Disk (MiB) | Max Joints | Max Morphs | Mesh Comp Threshold | KTX2 Threshold |
| --- | ---: | ---: | ---: | ---: | ---: | ---: | ---: | ---: | ---: |
| `mobile-web` | 100,000 | 25 | 48.0 | 2048 | 15.0 | 64 | 8 | > 10,000 tris | > 512 px |
| `android-xr` | 75,000 | 15 | 32.0 | 2048 | 12.0 | 64 | 4 | > 5,000 tris | > 512 px |
| `ecommerce-viewer` | 250,000 | 40 | 96.0 | 2048 | 25.0 | 128 | 16 | > 25,000 tris | > 1024 px |
| `strict-60fps` | 30,000 | 8 | 16.0 | 1024 | 5.0 | 32 | 4 | > 2,000 tris | > 256 px |

`strict-60fps` sets `strict_compression: true`, promoting `MISSING_KTX2_COMPRESSION` and
`MISSING_MESH_COMPRESSION` from `warning` to `error`.

## Decoded GPU VRAM Estimation

- **PNG / JPEG / WebP**: GPUs upload uncompressed 8-bit images as `RGBA8888` (`4 bytes/pixel`, or `8 bytes/pixel` for 16-bit PNG) multiplied by `4/3` (`1.333x`) for mipmap chains.
- **KTX2 (`KHR_texture_basisu` / block-compressed)**: BasisLZ/ETC1S estimates `0.5 bytes/pixel`, UASTC/BC7/ASTC4x4 estimates `1.0 byte/pixel`, multiplied by `4/3` when mipmapped (`levelCount != 1`).
- **VRAM Bomb Flag (`TEXTURE_VRAM_BOMB`)**: Raised when an uncompressed image decodes to `>= 16.0 MiB` GPU VRAM with `>= 8.0x` amplification over its compressed disk bytes.

## Exit Codes

- `0`: Asset satisfies all error-level budget checks (and warning checks if `--fail-on-warning` is passed).
- `1`: One or more budget limits failed (`--out` and `--svg` still emit `FAIL` artifacts).
- `2`: CLI argument error (`E_ARGUMENT`), unsafe path/symlink/traversal (`E_UNSAFE_PATH`), malformed asset (`E_INPUT_INVALID` / `E_JSON` / `E_SCHEMA`), I/O error (`E_READ_ERROR` / `E_IO`), or existing `--out`/`--svg` target (`E_OUTPUT_EXISTS`).
