#!/usr/bin/env python3
"""Deterministic pure-Python generator for PolyBudget example GLBs and demo SVG."""

from __future__ import annotations

import json
from pathlib import Path
import struct
import sys
import zlib

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from polybudget.cli import audit_asset  # noqa: E402


def make_minimal_png(width: int, height: int, *, bit_depth: int = 8, color_type: int = 6) -> bytes:
    """Build a valid minimal PNG stream with exact IHDR dimensions."""
    def chunk(tag: bytes, data: bytes) -> bytes:
        crc = zlib.crc32(tag + data) & 0xFFFFFFFF
        return struct.pack(">I", len(data)) + tag + data + struct.pack(">I", crc)

    ihdr = struct.pack(">IIBBBBB", width, height, bit_depth, color_type, 0, 0, 0)
    idat = zlib.compress(b"\x00\x00\x00\x00\x00")
    return b"\x89PNG\r\n\x1a\n" + chunk(b"IHDR", ihdr) + chunk(b"IDAT", idat) + chunk(b"IEND", b"")


def make_minimal_jpeg(width: int, height: int, *, components: int = 3) -> bytes:
    """Build a valid minimal JPEG byte stream containing an SOF0 marker."""
    sof0_body = struct.pack(">BHHB", 8, height, width, components) + b"\x01\x11\x00\x02\x11\x01\x03\x11\x01"
    sof0 = b"\xff\xc0" + struct.pack(">H", len(sof0_body) + 2) + sof0_body
    return b"\xff\xd8" + sof0 + b"\xff\xda\x00\x08\x01\x01\x00\x00?\x00\xff\xd9"


def make_minimal_webp(width: int, height: int, *, variant: str = "VP8X") -> bytes:
    """Build a valid minimal WebP header (VP8X, VP8, or VP8L)."""
    if variant == "VP8X":
        payload = b"WEBP" + b"VP8X" + struct.pack("<I", 10) + b"\x10\x00\x00\x00"
        payload += (width - 1).to_bytes(3, "little") + (height - 1).to_bytes(3, "little")
        return b"RIFF" + struct.pack("<I", len(payload)) + payload
    if variant == "VP8L":
        bits = ((width - 1) & 0x3FFF) | (((height - 1) & 0x3FFF) << 14)
        body = b"\x2f" + struct.pack("<I", bits)
        payload = b"WEBP" + b"VP8L" + struct.pack("<I", len(body)) + body
        return b"RIFF" + struct.pack("<I", len(payload)) + payload
    # Lossy VP8
    body = b"\x00\x00\x00" + b"\x9d\x01\x2a" + struct.pack("<HH", width & 0x3FFF, height & 0x3FFF)
    payload = b"WEBP" + b"VP8 " + struct.pack("<I", len(body)) + body
    return b"RIFF" + struct.pack("<I", len(payload)) + payload


def make_minimal_ktx2(
    width: int,
    height: int,
    *,
    vk_format: int = 0,
    level_count: int = 10,
    supercompression: int = 2,
    payload_size: int = 128,
) -> bytes:
    """Build a valid minimal KTX2 header (80 bytes + optional level index/payload)."""
    header = bytearray(80)
    header[0:12] = b"\xabKTX 20\xbb\r\n\x1a\n"
    struct.pack_into(
        "<9I",
        header,
        12,
        vk_format,
        1,  # typeSize
        width,
        height,
        0,  # pixelDepth
        0,  # layerCount
        1,  # faceCount
        level_count,
        supercompression,
    )
    return bytes(header) + (b"\x00" * payload_size)


def build_synthetic_glb(
    *,
    triangle_count: int,
    primitive_count: int = 1,
    material_count: int = 1,
    images: list[tuple[bytes, str, str]] | None = None,
    has_draco: bool = False,
    has_ktx2: bool = False,
    skin_joints: int = 0,
    morph_targets: int = 0,
) -> bytes:
    """Build a deterministic valid GLB 2.0 binary matching requested metrics."""
    bin_parts = bytearray()
    buffer_views: list[dict] = []
    accessors: list[dict] = []

    def append_bin(blob: bytes) -> tuple[int, int]:
        while len(bin_parts) % 4 != 0:
            bin_parts.append(0)
        offset = len(bin_parts)
        bin_parts.extend(blob)
        return offset, len(blob)

    # Create a compact vertex buffer of 3 vertices reused across triangles via uint16 indices
    verts = struct.pack("<9f", 0.0, 0.0, 0.0, 1.0, 0.0, 0.0, 0.0, 1.0, 0.0)
    pos_off, pos_len = append_bin(verts)
    buffer_views.append({"buffer": 0, "byteOffset": pos_off, "byteLength": pos_len, "target": 34962})
    accessors.append(
        {
            "bufferView": 0,
            "componentType": 5126,
            "count": 3,
            "type": "VEC3",
            "min": [0.0, 0.0, 0.0],
            "max": [1.0, 1.0, 0.0],
        }
    )

    # Distribute triangles across primitives evenly
    base_tris, rem_tris = divmod(max(1, triangle_count), max(1, primitive_count))
    primitives: list[dict] = []
    for p_idx in range(primitive_count):
        p_tris = base_tris + (1 if p_idx < rem_tris else 0)
        if p_tris < 1:
            p_tris = 1
        idx_count = p_tris * 3
        idx_blob = struct.pack("<3H", 0, 1, 2) * p_tris
        idx_off, idx_len = append_bin(idx_blob)
        bv_idx = len(buffer_views)
        buffer_views.append({"buffer": 0, "byteOffset": idx_off, "byteLength": idx_len, "target": 34963})
        acc_idx = len(accessors)
        accessors.append(
            {
                "bufferView": bv_idx,
                "componentType": 5123,
                "count": idx_count,
                "type": "SCALAR",
            }
        )
        prim: dict = {
            "attributes": {"POSITION": 0},
            "indices": acc_idx,
            "mode": 4,
            "material": p_idx % max(1, material_count),
        }
        if has_draco:
            prim["extensions"] = {"KHR_draco_mesh_compression": {"bufferView": bv_idx, "attributes": {"POSITION": 0}}}
        if morph_targets > 0 and p_idx == 0:
            prim["targets"] = [{"POSITION": 0} for _ in range(morph_targets)]
        primitives.append(prim)

    gltf_images: list[dict] = []
    gltf_textures: list[dict] = []
    for idx, (raw_img, mime, name) in enumerate(images or []):
        img_off, img_len = append_bin(raw_img)
        bv_idx = len(buffer_views)
        buffer_views.append({"buffer": 0, "byteOffset": img_off, "byteLength": img_len})
        gltf_images.append({"bufferView": bv_idx, "mimeType": mime, "name": name})
        tex_entry: dict = {"source": idx}
        if mime == "image/ktx2":
            tex_entry = {"extensions": {"KHR_texture_basisu": {"source": idx}}}
        gltf_textures.append(tex_entry)

    while len(bin_parts) % 4 != 0:
        bin_parts.append(0)

    materials = [{"name": f"Material_{i}", "pbrMetallicRoughness": {}} for i in range(max(1, material_count))]
    nodes: list[dict] = [{"mesh": 0, "name": "ChairRoot"}]
    scene_nodes = [0]

    skins = []
    if skin_joints > 0:
        joint_ids = []
        for j in range(skin_joints):
            joint_ids.append(len(nodes))
            nodes.append({"name": f"Joint_{j}"})
        skins.append({"joints": joint_ids})
        nodes[0]["skin"] = 0

    extensions_used = []
    if has_draco:
        extensions_used.append("KHR_draco_mesh_compression")
    if has_ktx2 or any(mime == "image/ktx2" for _, mime, _ in (images or [])):
        extensions_used.append("KHR_texture_basisu")

    gltf: dict = {
        "asset": {"version": "2.0", "generator": "polybudget-fixture-builder"},
        "scene": 0,
        "scenes": [{"nodes": scene_nodes}],
        "nodes": nodes,
        "meshes": [{"name": "ChairMesh", "primitives": primitives}],
        "materials": materials,
        "buffers": [{"byteLength": len(bin_parts)}],
        "bufferViews": buffer_views,
        "accessors": accessors,
    }
    if gltf_images:
        gltf["images"] = gltf_images
        gltf["textures"] = gltf_textures
    if skins:
        gltf["skins"] = skins
    if extensions_used:
        gltf["extensionsUsed"] = extensions_used

    json_bytes = bytearray(json.dumps(gltf, separators=(",", ":")).encode("utf-8"))
    while len(json_bytes) % 4 != 0:
        json_bytes.extend(b" ")

    total_len = 12 + 8 + len(json_bytes) + 8 + len(bin_parts)
    header = struct.pack("<4sII", b"glTF", 2, total_len)
    json_hdr = struct.pack("<I4s", len(json_bytes), b"JSON")
    bin_hdr = struct.pack("<I4s", len(bin_parts), b"BIN\x00")
    return header + json_hdr + bytes(json_bytes) + bin_hdr + bytes(bin_parts)


def render_demo_svg(clean_rep: dict, bomb_rep: dict) -> str:
    """Render high-contrast PASS vs FAIL comparison SVG for README."""
    cm = clean_rep["metrics"]
    bm = bomb_rep["metrics"]
    cb = clean_rep["budget"]

    return f"""<svg xmlns="http://www.w3.org/2000/svg" width="960" height="490" viewBox="0 0 960 490" role="img" aria-labelledby="pb-demo-title pb-demo-desc">
  <title id="pb-demo-title">PolyBudget: Lighthouse for .glb 3D Assets in CI (PASS vs FAIL)</title>
  <desc id="pb-demo-desc">Zero-dependency Python 3.11+ standard-library glTF/GLB auditor comparing clean-chair.glb (Grade {clean_rep['grade']}, {clean_rep['score']}/100, PASS) against vram-bomb-chair.glb (Grade {bomb_rep['grade']}, {bomb_rep['score']}/100, FAIL).</desc>

  <rect width="960" height="490" rx="14" fill="#0f172a"/>
  <rect x="16" y="16" width="928" height="458" rx="10" fill="#111827" stroke="#1e293b" stroke-width="1.5"/>

  <!-- Header -->
  <rect x="16" y="16" width="928" height="72" rx="10" fill="#1e293b"/>
  <rect x="16" y="72" width="928" height="16" fill="#1e293b"/>
  <text x="38" y="48" font-family="ui-sans-serif, system-ui, -apple-system, sans-serif" font-size="22" font-weight="700" fill="#f8fafc">PolyBudget</text>
  <text x="172" y="48" font-family="ui-monospace, SFMono-Regular, Menlo, Consolas, monospace" font-size="13.5" fill="#7dd3fc">Lighthouse for .glb 3D assets in CI</text>
  <text x="38" y="70" font-family="ui-sans-serif, system-ui, -apple-system, sans-serif" font-size="12" fill="#94a3b8">Python 3.11+ Stdlib Only &#183; Zero GPU &#183; Decoded VRAM Probe &#183; Non-Overwriting --out</text>

  <rect x="734" y="34" width="188" height="32" rx="16" fill="#0f172a" stroke="#334155" stroke-width="1.2"/>
  <circle cx="754" cy="50" r="4.5" fill="#38bdf8"/>
  <text x="766" y="54" font-family="ui-monospace, SFMono-Regular, Menlo, Consolas, monospace" font-size="11.5" font-weight="700" fill="#bae6fd">PRESET: mobile-web</text>

  <!-- Left Card: PASS -->
  <g transform="translate(36 106)">
    <rect width="434" height="316" rx="10" fill="#0b1220" stroke="#16a34a" stroke-width="1.5"/>
    <rect width="434" height="44" rx="10" fill="#052e16"/>
    <rect y="30" width="434" height="14" fill="#052e16"/>
    <text x="18" y="28" font-family="ui-sans-serif, system-ui, sans-serif" font-size="15" font-weight="700" fill="#dcfce7">examples/clean-chair.glb</text>
    <rect x="292" y="9" width="126" height="26" rx="13" fill="#166534" stroke="#22c55e" stroke-width="1"/>
    <text x="355" y="26" text-anchor="middle" font-family="ui-monospace, Menlo, Consolas, monospace" font-size="12" font-weight="700" fill="#f0fdf4">GRADE {clean_rep['grade']} &#183; {clean_rep['score']}</text>

    <text x="18" y="68" font-family="ui-monospace, Menlo, Consolas, monospace" font-size="11.2" fill="#7dd3fc">$ python -B -m polybudget check examples/clean-chair.glb</text>
    <line x1="18" y1="82" x2="416" y2="82" stroke="#1e293b"/>

    <text x="18" y="108" font-family="ui-sans-serif, system-ui, sans-serif" font-size="12.5" font-weight="700" fill="#e2e8f0">Decoded VRAM</text>
    <text x="170" y="108" font-family="ui-monospace, Menlo, Consolas, monospace" font-size="11.5" fill="#86efac">{cm['total_texture_vram_mib']:.2f} / {cb['max_texture_vram_mib']:.0f} MiB</text>
    <text x="310" y="108" font-family="ui-sans-serif, system-ui, sans-serif" font-size="11.5" fill="#94a3b8">KTX2 BasisU</text>

    <text x="18" y="136" font-family="ui-sans-serif, system-ui, sans-serif" font-size="12.5" font-weight="700" fill="#e2e8f0">Draw Calls</text>
    <text x="170" y="136" font-family="ui-monospace, Menlo, Consolas, monospace" font-size="11.5" fill="#86efac">{cm['draw_call_estimate']} / {cb['max_draw_calls']}</text>
    <text x="310" y="136" font-family="ui-sans-serif, system-ui, sans-serif" font-size="11.5" fill="#94a3b8">Merged materials</text>

    <text x="18" y="164" font-family="ui-sans-serif, system-ui, sans-serif" font-size="12.5" font-weight="700" fill="#e2e8f0">Triangles</text>
    <text x="170" y="164" font-family="ui-monospace, Menlo, Consolas, monospace" font-size="11.5" fill="#86efac">{cm['triangle_count']:,} / {cb['max_triangles']:,}</text>
    <text x="310" y="164" font-family="ui-sans-serif, system-ui, sans-serif" font-size="11.5" fill="#94a3b8">Clean LOD</text>

    <text x="18" y="192" font-family="ui-sans-serif, system-ui, sans-serif" font-size="12.5" font-weight="700" fill="#e2e8f0">Compression</text>
    <text x="170" y="192" font-family="ui-monospace, Menlo, Consolas, monospace" font-size="11.5" fill="#86efac">Draco + KTX2</text>
    <text x="310" y="192" font-family="ui-sans-serif, system-ui, sans-serif" font-size="11.5" fill="#94a3b8">Exit code: 0</text>

    <line x1="18" y1="216" x2="416" y2="216" stroke="#1e293b"/>
    <rect x="18" y="232" width="398" height="66" rx="6" fill="#0f172a" stroke="#1e293b"/>
    <text x="30" y="255" font-family="ui-sans-serif, system-ui, sans-serif" font-size="11.5" font-weight="700" fill="#cbd5e1">--out &lt;new_dir&gt; Deterministic Bundle</text>
    <text x="30" y="278" font-family="ui-monospace, Menlo, Consolas, monospace" font-size="11" fill="#86efac">report.json &#183; report.md &#183; report.html &#183; budget-card.svg</text>
  </g>

  <!-- Right Card: FAIL -->
  <g transform="translate(490 106)">
    <rect width="434" height="316" rx="10" fill="#0b1220" stroke="#dc2626" stroke-width="1.5"/>
    <rect width="434" height="44" rx="10" fill="#450a0a"/>
    <rect y="30" width="434" height="14" fill="#450a0a"/>
    <text x="18" y="28" font-family="ui-sans-serif, system-ui, sans-serif" font-size="15" font-weight="700" fill="#fee2e2">examples/vram-bomb-chair.glb</text>
    <rect x="292" y="9" width="126" height="26" rx="13" fill="#991b1b" stroke="#ef4444" stroke-width="1"/>
    <text x="355" y="26" text-anchor="middle" font-family="ui-monospace, Menlo, Consolas, monospace" font-size="12" font-weight="700" fill="#fef2f2">GRADE {bomb_rep['grade']} &#183; {bomb_rep['score']}</text>

    <text x="18" y="68" font-family="ui-monospace, Menlo, Consolas, monospace" font-size="11.2" fill="#fda4af">$ python -B -m polybudget check examples/vram-bomb-chair.glb</text>
    <line x1="18" y1="82" x2="416" y2="82" stroke="#1e293b"/>

    <text x="18" y="108" font-family="ui-sans-serif, system-ui, sans-serif" font-size="12.5" font-weight="700" fill="#e2e8f0">Decoded VRAM</text>
    <text x="170" y="108" font-family="ui-monospace, Menlo, Consolas, monospace" font-size="11.5" fill="#fca5a5">{bm['total_texture_vram_mib']:.1f} / {cb['max_texture_vram_mib']:.0f} MiB</text>
    <text x="310" y="108" font-family="ui-sans-serif, system-ui, sans-serif" font-size="11.5" fill="#fda4af">4x 4096px PNG/JPG</text>

    <text x="18" y="136" font-family="ui-sans-serif, system-ui, sans-serif" font-size="12.5" font-weight="700" fill="#e2e8f0">Draw Calls</text>
    <text x="170" y="136" font-family="ui-monospace, Menlo, Consolas, monospace" font-size="11.5" fill="#fca5a5">{bm['draw_call_estimate']} / {cb['max_draw_calls']}</text>
    <text x="310" y="136" font-family="ui-sans-serif, system-ui, sans-serif" font-size="11.5" fill="#fda4af">48 primitives</text>

    <text x="18" y="164" font-family="ui-sans-serif, system-ui, sans-serif" font-size="12.5" font-weight="700" fill="#e2e8f0">Triangles</text>
    <text x="170" y="164" font-family="ui-monospace, Menlo, Consolas, monospace" font-size="11.5" fill="#fde68a">{bm['triangle_count']:,} / {cb['max_triangles']:,}</text>
    <text x="310" y="164" font-family="ui-sans-serif, system-ui, sans-serif" font-size="11.5" fill="#fda4af">No Draco/Meshopt</text>

    <text x="18" y="192" font-family="ui-sans-serif, system-ui, sans-serif" font-size="12.5" font-weight="700" fill="#e2e8f0">Disk vs GPU</text>
    <text x="170" y="192" font-family="ui-monospace, Menlo, Consolas, monospace" font-size="11.5" fill="#fca5a5">{bm['file_size_mib']:.2f} MiB &#8594; {bm['total_texture_vram_mib']:.0f} MiB</text>
    <text x="310" y="192" font-family="ui-sans-serif, system-ui, sans-serif" font-size="11.5" fill="#fda4af">Exit code: 1</text>

    <line x1="18" y1="216" x2="416" y2="216" stroke="#1e293b"/>
    <rect x="18" y="232" width="398" height="66" rx="6" fill="#0f172a" stroke="#1e293b"/>
    <text x="30" y="255" font-family="ui-sans-serif, system-ui, sans-serif" font-size="11.5" font-weight="700" fill="#fecaca">Actionable Prescriptions</text>
    <text x="30" y="278" font-family="ui-monospace, Menlo, Consolas, monospace" font-size="10.8" fill="#fca5a5">Transcode to KTX2 (-256 MiB) &#183; Merge primitives (-46 DC)</text>
  </g>

  <!-- Footer -->
  <text x="36" y="454" font-family="ui-sans-serif, system-ui, sans-serif" font-size="11.5" fill="#94a3b8">Exit codes: 0 (pass) &#183; 1 (budget exceeded) &#183; 2 (input/arg error or E_OUTPUT_EXISTS). Static header &amp; glTF inspection only; zero GPU required.</text>
</svg>
"""


def main(argv: list[str] | None = None) -> None:
    import argparse

    parser = argparse.ArgumentParser(description="Generate PolyBudget example GLBs and demo SVG.")
    parser.add_argument("--out-root", type=Path, default=ROOT, help="Output repository root (default: repo root).")
    args = parser.parse_args(argv)

    out_root = args.out_root
    examples_dir = out_root / "examples"
    assets_dir = out_root / "docs" / "assets"
    examples_dir.mkdir(parents=True, exist_ok=True)
    assets_dir.mkdir(parents=True, exist_ok=True)

    clean_bytes = build_synthetic_glb(
        triangle_count=1_200,
        primitive_count=2,
        material_count=2,
        images=[(make_minimal_ktx2(1024, 1024, vk_format=0, level_count=10, supercompression=2), "image/ktx2", "chair_albedo.ktx2")],
        has_draco=True,
        has_ktx2=True,
    )
    (examples_dir / "clean-chair.glb").write_bytes(clean_bytes)

    bomb_images = [
        (make_minimal_png(4096, 4096), "image/png", "albedo_4k.png"),
        (make_minimal_png(4096, 4096), "image/png", "normal_4k.png"),
        (make_minimal_jpeg(4096, 4096), "image/jpeg", "orm_4k.jpg"),
        (make_minimal_jpeg(4096, 4096), "image/jpeg", "emissive_4k.jpg"),
    ]
    bomb_bytes = build_synthetic_glb(
        triangle_count=18_000,
        primitive_count=48,
        material_count=2,
        images=bomb_images,
        has_draco=False,
        has_ktx2=False,
    )
    (examples_dir / "vram-bomb-chair.glb").write_bytes(bomb_bytes)

    clean_rep, clean_code = audit_asset(examples_dir / "clean-chair.glb", preset="mobile-web")
    bomb_rep, bomb_code = audit_asset(examples_dir / "vram-bomb-chair.glb", preset="mobile-web")
    assert clean_code == 0, clean_rep
    assert bomb_code == 1, bomb_rep

    demo_svg = render_demo_svg(clean_rep, bomb_rep)
    (assets_dir / "polybudget-demo.svg").write_text(demo_svg, encoding="utf-8", newline="\n")
    print(f"Generated clean-chair.glb (score={clean_rep['score']}, grade={clean_rep['grade']}, exit={clean_code})")
    print(f"Generated vram-bomb-chair.glb (score={bomb_rep['score']}, grade={bomb_rep['grade']}, vram={bomb_rep['metrics']['total_texture_vram_mib']} MiB, exit={bomb_code})")


if __name__ == "__main__":
    main()
