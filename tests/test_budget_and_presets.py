"""Tests for built-in presets, custom budgets, scoring, and savings prescriptions."""

from __future__ import annotations

import json
from pathlib import Path
import sys
import tempfile
import unittest

REPO_ROOT = Path(__file__).resolve().parent.parent
if str(REPO_ROOT) not in sys.path:
    sys.path.insert(0, str(REPO_ROOT))

from examples.generate_examples import (  # noqa: E402
    build_synthetic_glb,
    make_minimal_jpeg,
    make_minimal_ktx2,
    make_minimal_png,
)
from polybudget.cli import audit_asset  # noqa: E402
from polybudget.errors import InputError  # noqa: E402
from polybudget.presets import PRESET_NAMES  # noqa: E402


class BudgetAndPresetsTests(unittest.TestCase):
    def test_all_four_presets_evaluate_clean_and_bomb_assets(self) -> None:
        clean_glb = build_synthetic_glb(
            triangle_count=1_200,
            primitive_count=2,
            material_count=2,
            images=[(make_minimal_ktx2(1024, 1024), "image/ktx2", "albedo.ktx2")],
            has_draco=True,
            has_ktx2=True,
        )
        bomb_glb = build_synthetic_glb(
            triangle_count=30_000,
            primitive_count=48,
            material_count=2,
            images=[
                (make_minimal_png(4096, 4096), "image/png", "albedo.png"),
                (make_minimal_png(4096, 4096), "image/png", "normal.png"),
                (make_minimal_jpeg(4096, 4096), "image/jpeg", "orm.jpg"),
                (make_minimal_jpeg(4096, 4096), "image/jpeg", "emissive.jpg"),
            ],
            has_draco=False,
            has_ktx2=False,
        )
        with tempfile.TemporaryDirectory() as tmp:
            clean_path = Path(tmp) / "clean.glb"
            bomb_path = Path(tmp) / "bomb.glb"
            clean_path.write_bytes(clean_glb)
            bomb_path.write_bytes(bomb_glb)

            for preset in PRESET_NAMES:
                with self.subTest(preset=preset):
                    clean_rep, clean_code = audit_asset(clean_path, preset=preset)
                    self.assertEqual(clean_code, 0)
                    self.assertEqual(clean_rep["grade"], "A")
                    self.assertGreaterEqual(clean_rep["score"], 90)

                    bomb_rep, bomb_code = audit_asset(bomb_path, preset=preset)
                    self.assertEqual(bomb_code, 1)
                    self.assertEqual(bomb_rep["grade"], "F")
                    codes = {f["code"] for f in bomb_rep["findings"]}
                    self.assertIn("DRAW_CALL_BUDGET_EXCEEDED", codes)
                    self.assertIn("VRAM_BUDGET_EXCEEDED", codes)
                    self.assertIn("TEXTURE_DIMENSION_EXCEEDED", codes)
                    self.assertIn("TEXTURE_VRAM_BOMB", codes)
                    self.assertIn("MISSING_KTX2_COMPRESSION", codes)
                    self.assertIn("MISSING_MESH_COMPRESSION", codes)
                    self.assertGreaterEqual(len(bomb_rep["prescriptions"]), 3)

    def test_custom_budget_overrides_and_schema_validation(self) -> None:
        glb = build_synthetic_glb(triangle_count=5_000, primitive_count=10, material_count=1)
        with tempfile.TemporaryDirectory() as tmp:
            asset_path = Path(tmp) / "mesh.glb"
            asset_path.write_bytes(glb)

            strict_budget = Path(tmp) / "strict.json"
            strict_budget.write_text(json.dumps({"max_draw_calls": 4, "max_triangles": 4000}), encoding="utf-8")
            rep, code = audit_asset(asset_path, preset="mobile-web", budget_path=strict_budget)
            self.assertEqual(code, 1)
            codes = {f["code"] for f in rep["findings"]}
            self.assertEqual(codes, {"DRAW_CALL_BUDGET_EXCEEDED", "TRIANGLE_BUDGET_EXCEEDED"})

            bad_budget = Path(tmp) / "bad.json"
            bad_budget.write_text(json.dumps({"unknown_key": 123}), encoding="utf-8")
            with self.assertRaises(InputError) as ctx:
                audit_asset(asset_path, budget_path=bad_budget)
            self.assertEqual(ctx.exception.code, "E_SCHEMA")

            dup_budget = Path(tmp) / "dup.json"
            dup_budget.write_text('{"max_draw_calls": 5, "max_draw_calls": 10}', encoding="utf-8")
            with self.assertRaises(InputError) as ctx_dup:
                audit_asset(asset_path, budget_path=dup_budget)
            self.assertEqual(ctx_dup.exception.code, "E_JSON")

    def test_fail_on_warning_escalates_missing_compression(self) -> None:
        # Within mobile-web triangles/VRAM, but large uncompressed PNG >512px triggers warning
        glb = build_synthetic_glb(
            triangle_count=2_000,
            primitive_count=2,
            images=[(make_minimal_png(1024, 1024), "image/png", "albedo.png")],
            has_draco=True,
            has_ktx2=False,
        )
        with tempfile.TemporaryDirectory() as tmp:
            p = Path(tmp) / "warn.glb"
            p.write_bytes(glb)
            rep_default, code_default = audit_asset(p, preset="mobile-web", fail_on_warning=False)
            self.assertEqual(code_default, 0)
            self.assertEqual(rep_default["summary"]["warnings"], 1)

            rep_strict, code_strict = audit_asset(p, preset="mobile-web", fail_on_warning=True)
            self.assertEqual(code_strict, 1)
            self.assertEqual(rep_strict["status"], "fail")


if __name__ == "__main__":
    unittest.main()
