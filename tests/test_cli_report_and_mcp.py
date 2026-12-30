"""Tests for CLI exit codes, non-overwriting --out/--svg, HTML XSS safety, and MCP parity."""

from __future__ import annotations

import ast
from dataclasses import dataclass
import importlib
import json
from pathlib import Path
import subprocess
import sys
import tempfile
import types
import unittest
import xml.etree.ElementTree as ET

REPO_ROOT = Path(__file__).resolve().parent.parent
if str(REPO_ROOT) not in sys.path:
    sys.path.insert(0, str(REPO_ROOT))

from examples.generate_examples import (  # noqa: E402
    build_synthetic_glb,
    make_minimal_jpeg,
    make_minimal_ktx2,
    make_minimal_png,
)


def _run_cli(*args: str) -> subprocess.CompletedProcess[str]:
    return subprocess.run(
        [sys.executable, "-B", "-m", "polybudget", *args],
        cwd=str(REPO_ROOT),
        capture_output=True,
        text=True,
        encoding="utf-8",
    )


class CliReportAndMcpTests(unittest.TestCase):
    def test_version_flag_and_report_tool_version(self) -> None:
        ver_proc = _run_cli("--version")
        self.assertEqual(ver_proc.returncode, 0, ver_proc.stderr)
        self.assertEqual(ver_proc.stdout.strip(), "polybudget 0.1.0")

        clean_bytes = build_synthetic_glb(triangle_count=100)
        with tempfile.TemporaryDirectory() as tmp:
            asset = Path(tmp) / "chair.glb"
            asset.write_bytes(clean_bytes)
            check_proc = _run_cli("check", str(asset))
            self.assertEqual(check_proc.returncode, 0, check_proc.stderr)
            payload = json.loads(check_proc.stdout)
            self.assertEqual(payload["tool_version"], "0.1.0")

    def test_deterministic_out_bundle_svg_and_no_host_path_leaks(self) -> None:
        clean_bytes = build_synthetic_glb(
            triangle_count=1_200,
            primitive_count=2,
            material_count=2,
            images=[(make_minimal_ktx2(1024, 1024), "image/ktx2", "albedo.ktx2")],
            has_draco=True,
            has_ktx2=True,
        )
        with tempfile.TemporaryDirectory() as tmp:
            tmp_path = Path(tmp)
            asset = tmp_path / "clean-chair.glb"
            asset.write_bytes(clean_bytes)
            out1 = tmp_path / "out-1"
            out2 = tmp_path / "out-2"
            standalone_svg = tmp_path / "card.svg"

            p1 = _run_cli("check", str(asset), "--out", str(out1), "--svg", str(standalone_svg))
            p2 = _run_cli("check", str(asset), "--out", str(out2))
            self.assertEqual(p1.returncode, 0, p1.stderr)
            self.assertEqual(p2.returncode, 0, p2.stderr)
            self.assertEqual(p1.stdout, p2.stdout)

            for fname in ("report.json", "report.md", "report.html", "budget-card.svg"):
                self.assertTrue((out1 / fname).is_file(), fname)
                self.assertEqual((out1 / fname).read_bytes(), (out2 / fname).read_bytes(), fname)

            self.assertEqual(standalone_svg.read_bytes(), (out1 / "budget-card.svg").read_bytes())

            # Zero host paths, zero scripts, zero external URLs
            html_text = (out1 / "report.html").read_text(encoding="utf-8")
            self.assertIn("Content-Security-Policy", html_text)
            self.assertNotIn("<script", html_text.lower())
            self.assertNotIn("http://", html_text.lower())
            self.assertNotIn("https://", html_text.lower())
            self.assertNotIn(str(tmp_path), html_text)
            self.assertNotIn(str(tmp_path), (out1 / "report.json").read_text(encoding="utf-8"))

            svg_text = standalone_svg.read_text(encoding="utf-8")
            root = ET.fromstring(svg_text)
            self.assertTrue(root.tag.endswith("svg"))
            self.assertIn("PASS", svg_text)
            self.assertIn("GRADE", svg_text.upper())

    def test_html_xss_escaping_for_malicious_asset_and_image_names(self) -> None:
        xss_bytes = build_synthetic_glb(
            triangle_count=500,
            primitive_count=1,
            images=[(make_minimal_png(1024, 1024), "image/png", "<img src=x onerror=alert(1)>\"&")],
        )
        with tempfile.TemporaryDirectory() as tmp:
            tmp_path = Path(tmp)
            asset = tmp_path / "safe'name.glb"
            asset.write_bytes(xss_bytes)
            out_dir = tmp_path / "xss-out"
            proc = _run_cli("check", str(asset), "--out", str(out_dir))
            self.assertEqual(proc.returncode, 0, proc.stderr)
            html_text = (out_dir / "report.html").read_text(encoding="utf-8")
            self.assertNotIn("<img src=x", html_text)
            self.assertIn("&lt;img src=x onerror=alert(1)&gt;", html_text)
            ET.fromstring((out_dir / "budget-card.svg").read_text(encoding="utf-8"))

    def test_out_and_svg_refuse_existing_targets_with_exit_2(self) -> None:
        clean_bytes = build_synthetic_glb(triangle_count=100)
        with tempfile.TemporaryDirectory() as tmp:
            tmp_path = Path(tmp)
            asset = tmp_path / "chair.glb"
            asset.write_bytes(clean_bytes)

            empty_dir = tmp_path / "empty-dir"
            empty_dir.mkdir()
            existing_file = tmp_path / "existing.txt"
            existing_file.write_text("keep", encoding="utf-8")

            for target in (empty_dir, existing_file):
                with self.subTest(target=target.name):
                    proc = _run_cli("check", str(asset), "--out", str(target))
                    self.assertEqual(proc.returncode, 2)
                    self.assertEqual(proc.stdout, "")
                    err = json.loads(proc.stderr)
                    self.assertEqual(err["error"]["code"], "E_OUTPUT_EXISTS")

            proc_svg = _run_cli("check", str(asset), "--svg", str(existing_file))
            self.assertEqual(proc_svg.returncode, 2)
            self.assertEqual(json.loads(proc_svg.stderr)["error"]["code"], "E_OUTPUT_EXISTS")
            self.assertEqual(existing_file.read_text(encoding="utf-8"), "keep")

    def test_invalid_cli_args_and_markdown_output(self) -> None:
        clean_bytes = build_synthetic_glb(triangle_count=100)
        with tempfile.TemporaryDirectory() as tmp:
            asset = Path(tmp) / "chair.glb"
            asset.write_bytes(clean_bytes)

            bad = _run_cli("check", str(asset), "--unknown-flag")
            self.assertEqual(bad.returncode, 2)
            self.assertEqual(bad.stdout, "")
            self.assertEqual(json.loads(bad.stderr)["error"]["code"], "E_ARGUMENT")

            md = _run_cli("check", str(asset), "--format", "markdown")
            self.assertEqual(md.returncode, 0)
            self.assertIn("# PolyBudget Audit:", md.stdout)
            self.assertIn("Actionable Savings Prescriptions", md.stdout)

    def test_mcp_server_readonly_contract_and_parity(self) -> None:
        server_path = REPO_ROOT / "server.py"
        tree = ast.parse(server_path.read_text(encoding="utf-8"), filename=str(server_path))
        tool_funcs = [n for n in tree.body if isinstance(n, ast.FunctionDef) and n.name == "polybudget_audit"]
        self.assertEqual(len(tool_funcs), 1)
        func_node = tool_funcs[0]
        self.assertEqual([a.arg for a in func_node.args.args], ["asset_path", "preset"])

        docstring = ast.get_docstring(func_node, clean=False)
        mod_doc = ast.get_docstring(tree, clean=False)
        code_strings = [
            n.value
            for n in ast.walk(tree)
            if isinstance(n, ast.Constant) and isinstance(n.value, str) and n.value not in {docstring, mod_doc}
        ]
        for forbidden in ("--out", "--svg"):
            self.assertNotIn(forbidden, code_strings)

        saved = {
            k: sys.modules.get(k)
            for k in ("mcp", "mcp.server", "mcp.server.mcpserver", "mcp.server.mcpserver.exceptions", "mcp.types", "server")
        }
        recorded_tools: list[dict[str, object]] = []
        try:
            mcp_pkg = types.ModuleType("mcp")
            mcp_server_pkg = types.ModuleType("mcp.server")
            mcp_server_inner = types.ModuleType("mcp.server.mcpserver")
            mcp_exc = types.ModuleType("mcp.server.mcpserver.exceptions")
            mcp_types = types.ModuleType("mcp.types")

            class FakeToolError(Exception):
                pass

            @dataclass
            class FakeToolAnnotations:
                read_only_hint: bool = False
                open_world_hint: bool = True

            class FakeMCPServer:
                def __init__(self, name: str) -> None:
                    self.name = name

                def tool(self, *, annotations: FakeToolAnnotations):
                    def decorator(fn):
                        recorded_tools.append({"name": fn.__name__, "annotations": annotations})
                        return fn
                    return decorator

                def run(self, transport: str = "stdio") -> None:
                    pass

            mcp_server_pkg.MCPServer = FakeMCPServer
            mcp_exc.ToolError = FakeToolError
            mcp_types.ToolAnnotations = FakeToolAnnotations

            sys.modules["mcp"] = mcp_pkg
            sys.modules["mcp.server"] = mcp_server_pkg
            sys.modules["mcp.server.mcpserver"] = mcp_server_inner
            sys.modules["mcp.server.mcpserver.exceptions"] = mcp_exc
            sys.modules["mcp.types"] = mcp_types
            sys.modules.pop("server", None)

            server_mod = importlib.import_module("server")
            self.assertEqual(len(recorded_tools), 1)
            self.assertEqual(recorded_tools[0]["name"], "polybudget_audit")
            ann = recorded_tools[0]["annotations"]
            self.assertTrue(ann.read_only_hint)
            self.assertFalse(ann.open_world_hint)

            with tempfile.TemporaryDirectory() as tmp:
                clean_p = Path(tmp) / "clean.glb"
                clean_p.write_bytes(build_synthetic_glb(triangle_count=200, has_draco=True))
                bomb_p = Path(tmp) / "bomb.glb"
                bomb_p.write_bytes(
                    build_synthetic_glb(
                        triangle_count=12_000,
                        primitive_count=30,
                        images=[(make_minimal_jpeg(4096, 4096), "image/jpeg", "big.jpg")],
                    )
                )

                cli_clean = json.loads(_run_cli("check", str(clean_p)).stdout)
                mcp_clean = server_mod.polybudget_audit(str(clean_p))
                self.assertEqual(mcp_clean.exit_code, 0)
                self.assertEqual(mcp_clean.report, cli_clean)

                cli_bomb = json.loads(_run_cli("check", str(bomb_p)).stdout)
                mcp_bomb = server_mod.polybudget_audit(str(bomb_p))
                self.assertEqual(mcp_bomb.exit_code, 1)
                self.assertEqual(mcp_bomb.report, cli_bomb)
        finally:
            for k, v in saved.items():
                if v is None:
                    sys.modules.pop(k, None)
                else:
                    sys.modules[k] = v


if __name__ == "__main__":
    unittest.main()
