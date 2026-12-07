"""Tests for safe GLB 2.0 & glTF 2.0 parsing, bounds checks, and path containment."""

from __future__ import annotations

import json
import os
from pathlib import Path
import struct
import subprocess
import sys
import tempfile
import unittest

REPO_ROOT = Path(__file__).resolve().parent.parent
if str(REPO_ROOT) not in sys.path:
    sys.path.insert(0, str(REPO_ROOT))

from examples.generate_examples import (  # noqa: E402
    build_synthetic_glb,
    make_minimal_ktx2,
    make_minimal_png,
)
from polybudget.errors import InputError  # noqa: E402
from polybudget.glb_parser import parse_asset  # noqa: E402


class GlbAndGltfParserTests(unittest.TestCase):
    @staticmethod
    def _glb_with_nodes(nodes: list[dict], scenes: list[dict] | None = None) -> bytes:
        original = build_synthetic_glb(triangle_count=1)
        json_size = struct.unpack_from("<I", original, 12)[0]
        model = json.loads(original[20 : 20 + json_size])
        model["nodes"] = nodes
        model["scenes"] = scenes if scenes is not None else [{"nodes": [0]}]
        model["scene"] = 0
        encoded = json.dumps(model).encode("utf-8")
        encoded += b" " * (-len(encoded) % 4)
        tail = original[20 + json_size :]
        return struct.pack("<4sII", b"glTF", 2, 20 + len(encoded) + len(tail)) + struct.pack("<I4s", len(encoded), b"JSON") + encoded + tail

    def test_unused_shared_child_hierarchy_is_rejected(self) -> None:
        nodes = [{"mesh": 0}, {"children": [2, 3]}, {"children": [4]}, {"children": [4]}, {}]
        with tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp) / "unused-diamond.glb"
            path.write_bytes(self._glb_with_nodes(nodes))
            with self.assertRaises(InputError) as ctx:
                parse_asset(path)
            self.assertEqual(ctx.exception.code, "E_INPUT_INVALID")

    def test_scene_roots_are_validated_in_every_scene(self) -> None:
        nodes = [{"children": [1]}, {"mesh": 0}]
        with tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp) / "bad-scene-roots.glb"
            for bad_roots in ([True], [-1], [2], [1], [0, 0]):
                with self.subTest(roots=bad_roots):
                    path.write_bytes(self._glb_with_nodes(nodes, [{"nodes": [0]}, {"nodes": bad_roots}]))
                    with self.assertRaises(InputError) as ctx:
                        parse_asset(path)
                    self.assertEqual(ctx.exception.code, "E_INPUT_INVALID")

    def test_invalid_unused_node_structures_are_rejected(self) -> None:
        cases = [
            ([{"mesh": 0}, {"children": [2, 2]}, {}], "E_INPUT_INVALID"),
            ([{"mesh": 0}, {"children": [1]}], "E_INPUT_INVALID"),
            ([{"mesh": 0}, {"children": [2]}, {"children": [1]}], "E_INPUT_INVALID"),
            ([{"mesh": 0}, {"children": [True]}], "E_INPUT_INVALID"),
            ([{"mesh": 0}, {"children": [-1]}], "E_INPUT_INVALID"),
            ([{"mesh": 0}, {"children": [2]}], "E_INPUT_INVALID"),
            ([{"mesh": 0}, {"children": [0.0]}], "E_INPUT_INVALID"),
            ([{"mesh": 0}, {"children": "0"}], "E_SCHEMA"),
            ([{"mesh": 0}, []], "E_SCHEMA"),
            ([{"mesh": 0}, {"mesh": 1}], "E_INPUT_INVALID"),
        ]
        with tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp) / "unused-invalid.glb"
            for nodes, code in cases:
                with self.subTest(nodes=nodes):
                    path.write_bytes(self._glb_with_nodes(nodes))
                    with self.assertRaises(InputError) as ctx:
                        parse_asset(path)
                    self.assertEqual(ctx.exception.code, code)

    def test_node_cycles_are_rejected_without_meshes(self) -> None:
        model = {"asset": {"version": "2.0"}, "nodes": [{"children": [1]}, {"children": [0]}]}
        with tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp) / "no-mesh-cycle.gltf"
            path.write_text(json.dumps(model), encoding="utf-8")
            with self.assertRaises(InputError) as ctx:
                parse_asset(path)
            self.assertEqual(ctx.exception.code, "E_INPUT_INVALID")

    def test_root_reused_across_scenes_counts_only_active_scene(self) -> None:
        nodes = [{"children": [1, 2]}, {"mesh": 0}, {"mesh": 0}]
        with tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp) / "shared-scene-root.glb"
            path.write_bytes(self._glb_with_nodes(nodes, [{"nodes": [0]}, {"nodes": [0]}]))
            parsed = parse_asset(path)
            self.assertEqual(parsed.triangle_count, 2)
            self.assertEqual(parsed.draw_call_estimate, 2)

    def test_deep_unused_tree_is_validated_without_recursive_expansion(self) -> None:
        nodes = [{"mesh": 0}] + [{"children": [idx + 1]} for idx in range(1, 4999)] + [{}]
        with tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp) / "deep-unused-tree.glb"
            path.write_bytes(self._glb_with_nodes(nodes))
            parsed = parse_asset(path)
            self.assertEqual(parsed.triangle_count, 1)
            self.assertEqual(parsed.draw_call_estimate, 1)

    def test_unused_dag_cli_returns_invalid_within_deadline(self) -> None:
        nodes = [{"mesh": 0}] + [{"children": [idx + 1, idx + 2]} for idx in range(1, 33)] + [{"children": [34]}, {}]
        with tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp) / "unused-dag.glb"
            path.write_bytes(self._glb_with_nodes(nodes))
            result = subprocess.run(
                [sys.executable, "-B", "-m", "polybudget", "check", str(path)],
                cwd=REPO_ROOT,
                capture_output=True,
                text=True,
                timeout=5,
            )
            self.assertEqual(result.returncode, 2, result.stderr)
            self.assertEqual(json.loads(result.stderr)["error"]["code"], "E_INPUT_INVALID")

    def test_valid_glb_extracts_geometry_skins_morphs_and_extensions(self) -> None:
        glb = build_synthetic_glb(
            triangle_count=240,
            primitive_count=3,
            material_count=2,
            images=[(make_minimal_ktx2(1024, 1024), "image/ktx2", "albedo.ktx2")],
            has_draco=True,
            has_ktx2=True,
            skin_joints=24,
            morph_targets=5,
        )
        with tempfile.TemporaryDirectory() as tmp:
            p = Path(tmp) / "rigged.glb"
            p.write_bytes(glb)
            parsed = parse_asset(p)
            self.assertEqual(parsed.asset_name, "rigged.glb")
            self.assertEqual(parsed.asset_format, "glb")
            self.assertEqual(parsed.triangle_count, 240)
            self.assertEqual(parsed.primitive_count, 3)
            self.assertEqual(parsed.draw_call_estimate, 3)
            self.assertEqual(parsed.max_skin_joints, 24)
            self.assertEqual(parsed.max_morph_targets, 5)
            self.assertTrue(parsed.has_draco)
            self.assertTrue(parsed.has_ktx2_basisu)
            self.assertEqual(parsed.max_texture_dimension, 1024)

    def test_malformed_glb_headers_and_duplicate_json_keys_rejected(self) -> None:
        valid = bytearray(build_synthetic_glb(triangle_count=10))
        with tempfile.TemporaryDirectory() as tmp:
            tmp_path = Path(tmp)

            # Bad magic
            bad_magic = bytearray(valid)
            bad_magic[0:4] = b"NOPE"
            p1 = tmp_path / "bad_magic.glb"
            p1.write_bytes(bad_magic)
            with self.assertRaises(InputError) as ctx:
                parse_asset(p1)
            self.assertEqual(ctx.exception.code, "E_INPUT_INVALID")

            # Wrong GLB version
            bad_ver = bytearray(valid)
            struct.pack_into("<I", bad_ver, 4, 1)
            p2 = tmp_path / "bad_ver.glb"
            p2.write_bytes(bad_ver)
            with self.assertRaises(InputError) as ctx2:
                parse_asset(p2)
            self.assertEqual(ctx2.exception.code, "E_INPUT_INVALID")

            # Length mismatch
            bad_len = bytearray(valid)
            struct.pack_into("<I", bad_len, 8, len(valid) + 8)
            p3 = tmp_path / "bad_len.glb"
            p3.write_bytes(bad_len)
            with self.assertRaises(InputError) as ctx3:
                parse_asset(p3)
            self.assertEqual(ctx3.exception.code, "E_INPUT_INVALID")

            # Duplicate JSON key inside GLB JSON chunk
            dup_json = b'{"asset":{"version":"2.0"},"asset":{"version":"2.0"}}'
            while len(dup_json) % 4 != 0:
                dup_json += b" "
            dup_glb = struct.pack("<4sII", b"glTF", 2, 12 + 8 + len(dup_json)) + struct.pack("<I4s", len(dup_json), b"JSON") + dup_json
            p4 = tmp_path / "dup.glb"
            p4.write_bytes(dup_glb)
            with self.assertRaises(InputError) as ctx4:
                parse_asset(p4)
            self.assertEqual(ctx4.exception.code, "E_JSON")

    def test_out_of_bounds_bufferview_and_accessor_rejected(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            p = Path(tmp) / "oob.gltf"
            gltf = {
                "asset": {"version": "2.0"},
                "buffers": [{"uri": "data:application/octet-stream;base64,AAAA", "byteLength": 3}],
                "bufferViews": [{"buffer": 0, "byteOffset": 0, "byteLength": 10}],
            }
            p.write_text(json.dumps(gltf), encoding="utf-8")
            with self.assertRaises(InputError) as ctx:
                parse_asset(p)
            self.assertEqual(ctx.exception.code, "E_INPUT_INVALID")

    def test_gltf_local_containment_and_traversal_rejections(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp) / "pkg"
            (root / "textures").mkdir(parents=True)
            (Path(tmp) / "secret.bin").write_bytes(b"\x00" * 64)

            verts = struct.pack("<9f", 0.0, 0.0, 0.0, 1.0, 0.0, 0.0, 0.0, 1.0, 0.0)
            (root / "mesh.bin").write_bytes(verts)
            (root / "textures" / "albedo.png").write_bytes(make_minimal_png(512, 512))

            good_gltf = {
                "asset": {"version": "2.0"},
                "buffers": [{"uri": "mesh.bin", "byteLength": len(verts)}],
                "bufferViews": [{"buffer": 0, "byteOffset": 0, "byteLength": len(verts)}],
                "accessors": [{"bufferView": 0, "componentType": 5126, "count": 3, "type": "VEC3"}],
                "meshes": [{"primitives": [{"attributes": {"POSITION": 0}, "mode": 4}]}],
                "images": [{"uri": "textures/albedo.png", "mimeType": "image/png"}],
                "textures": [{"source": 0}],
            }
            good_path = root / "model.gltf"
            good_path.write_text(json.dumps(good_gltf), encoding="utf-8")
            parsed = parse_asset(good_path)
            self.assertEqual(parsed.asset_format, "gltf")
            self.assertEqual(parsed.triangle_count, 1)
            self.assertEqual(parsed.textures[0].name, "textures/albedo.png")
            self.assertEqual(parsed.max_texture_dimension, 512)

            # Reject traversal, absolute paths, and external schemes
            for bad_uri in ("../secret.bin", "/etc/passwd", "C:/secret.bin", "https://example.com/a.bin", "file:///tmp/a.bin"):
                with self.subTest(bad_uri=bad_uri):
                    bad_gltf = dict(good_gltf)
                    bad_gltf["buffers"] = [{"uri": bad_uri, "byteLength": 12}]
                    bad_path = root / "bad.gltf"
                    bad_path.write_text(json.dumps(bad_gltf), encoding="utf-8")
                    with self.assertRaises(InputError) as ctx:
                        parse_asset(bad_path)
                    self.assertEqual(ctx.exception.code, "E_UNSAFE_PATH")

            # Symlink escape check (skip if host OS disallows unprivileged symlinks)
            sym_path = root / "textures" / "link.png"
            try:
                os.symlink(Path(tmp) / "secret.bin", sym_path)
            except (OSError, NotImplementedError):
                return
            sym_gltf = dict(good_gltf)
            sym_gltf["images"] = [{"uri": "textures/link.png", "mimeType": "image/png"}]
            (root / "sym.gltf").write_text(json.dumps(sym_gltf), encoding="utf-8")
            with self.assertRaises(InputError) as ctx_sym:
                parse_asset(root / "sym.gltf")
            self.assertEqual(ctx_sym.exception.code, "E_UNSAFE_PATH")


if __name__ == "__main__":
    unittest.main()
