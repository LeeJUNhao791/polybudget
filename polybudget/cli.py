"""PolyBudget CLI entrypoint and audit orchestrator."""

from __future__ import annotations

import argparse
import json
from pathlib import Path
import sys
from typing import Any

from . import __version__
from .budget import evaluate_budget
from .errors import InputError, is_reparse_or_symlink
from .glb_parser import parse_asset
from .presets import DEFAULT_PRESET, PRESET_NAMES, load_budget_spec
from .report import render_json, render_markdown, write_report_bundle
from .svg_card import render_budget_card_svg


LIMITATIONS = [
    "Static header & glTF metadata inspection only; does not launch a GPU, rasterizer, or shader compiler.",
    "Decoded texture VRAM assumes standard GPU RGBA8888 upload with 1.33x mipmap chain (or BC/ASTC block estimate for KTX2 BasisU).",
    "Draw call count estimates one draw call per rendered scene primitive; runtime batching or custom shaders can alter actual GPU calls.",
    "Compressed geometry (Draco/Meshopt) triangle counts reflect declared glTF accessor counts without decompressing vertex payloads.",
]


class _PolyBudgetArgumentParser(argparse.ArgumentParser):
    """ArgumentParser that raises InputError instead of printing plain text and exiting."""

    def error(self, message: str) -> None:  # pragma: no cover - exercised via CLI tests
        raise InputError("E_ARGUMENT", message, "cli")


def _build_parser() -> _PolyBudgetArgumentParser:
    parser = _PolyBudgetArgumentParser(
        prog="polybudget",
        description="Lighthouse for .glb/.gltf 3D assets in CI: catch draw-call explosions, decoded texture VRAM bombs, and missing KTX2/Draco compression with zero GPU.",
    )
    parser.add_argument("--version", action="version", version=f"polybudget {__version__}")
    subparsers = parser.add_subparsers(dest="command", required=True)

    check_parser = subparsers.add_parser("check", help="Evaluate a .glb or .gltf asset against a performance budget.")
    check_parser.add_argument("asset_path", help="Path to the .glb or .gltf asset file.")
    check_parser.add_argument(
        "--preset",
        choices=PRESET_NAMES,
        default=DEFAULT_PRESET,
        help=f"Built-in device budget preset (default: {DEFAULT_PRESET}).",
    )
    check_parser.add_argument(
        "--budget",
        metavar="BUDGET_JSON",
        help="Optional custom budget JSON file overriding preset fields.",
    )
    check_parser.add_argument(
        "--fail-on-warning",
        action="store_true",
        help="Treat warning-severity findings (such as missing KTX2/Draco) as failures.",
    )
    check_parser.add_argument(
        "--format",
        choices=("json", "markdown"),
        default="json",
        help="Stdout report format (default: json).",
    )
    check_parser.add_argument(
        "--out",
        metavar="NEW_DIR",
        help="Write report.json, report.md, report.html, and budget-card.svg to a new directory.",
    )
    check_parser.add_argument(
        "--svg",
        metavar="SVG_PATH",
        help="Write standalone budget-card.svg to a new file path.",
    )
    return parser


def _validate_new_output_path(arg_value: str, *, expect_dir: bool) -> Path:
    out_path = Path(arg_value)
    if out_path.exists() or is_reparse_or_symlink(out_path):
        kind = "directory" if expect_dir else "file"
        raise InputError(
            "E_OUTPUT_EXISTS",
            f"Output {kind} path already exists (including empty directories); choose a new path.",
            out_path.name or ".",
        )
    parent = out_path.parent
    if not parent.exists() or not parent.is_dir():
        raise InputError("E_IO", "Output parent directory does not exist.", parent.name or ".")
    return out_path


def audit_asset(
    asset_path: str | Path,
    *,
    preset: str = DEFAULT_PRESET,
    budget_path: str | Path | None = None,
    fail_on_warning: bool = False,
) -> tuple[dict[str, Any], int]:
    """Run static GLB/glTF parsing, texture VRAM probing, and budget evaluation."""
    budget = load_budget_spec(preset, Path(budget_path) if budget_path is not None else None)
    parsed = parse_asset(Path(asset_path))
    evaluation = evaluate_budget(parsed, budget, fail_on_warning=fail_on_warning)
    parsed_dict = parsed.to_dict()
    textures = parsed_dict.pop("textures")

    report: dict[str, Any] = {
        "schema_version": 1,
        "tool": "polybudget",
        "tool_version": __version__,
        "status": evaluation["status"],
        "exit_code": evaluation["exit_code"],
        "score": evaluation["score"],
        "grade": evaluation["grade"],
        "asset_name": parsed_dict.pop("asset_name"),
        "asset_format": parsed_dict.pop("asset_format"),
        "asset_sha256": parsed_dict.pop("asset_sha256"),
        "budget": budget.to_dict(),
        "category_scores": evaluation["category_scores"],
        "summary": evaluation["summary"],
        "metrics": parsed_dict,
        "textures": textures,
        "findings": evaluation["findings"],
        "prescriptions": evaluation["prescriptions"],
        "limitations": list(LIMITATIONS),
    }
    return report, evaluation["exit_code"]


def _emit_error(exc: InputError) -> int:
    payload = {
        "error": {
            "code": exc.code,
            "message": exc.message,
            "location": exc.location,
        }
    }
    sys.stderr.write(json.dumps(payload, indent=2, ensure_ascii=True) + "\n")
    return 2


def main(argv: list[str] | None = None) -> int:
    """CLI entrypoint returning exit code 0 (pass), 1 (budget fail), or 2 (error)."""
    parser = _build_parser()
    try:
        args = parser.parse_args(argv)
        if args.command != "check":  # pragma: no cover
            raise InputError("E_ARGUMENT", f"Unsupported command: {args.command}", "cli")
        out_path = _validate_new_output_path(args.out, expect_dir=True) if args.out is not None else None
        svg_path = _validate_new_output_path(args.svg, expect_dir=False) if args.svg is not None else None

        report, exit_code = audit_asset(
            args.asset_path,
            preset=args.preset,
            budget_path=args.budget,
            fail_on_warning=args.fail_on_warning,
        )
        if out_path is not None:
            try:
                write_report_bundle(out_path, report)
            except FileExistsError as exc:
                raise InputError("E_OUTPUT_EXISTS", "Output directory already exists.", out_path.name or ".") from exc
            except OSError as exc:
                raise InputError("E_IO", f"Cannot write output bundle: {exc}", out_path.name or ".") from exc

        if svg_path is not None:
            try:
                svg_path.write_text(render_budget_card_svg(report), encoding="utf-8", newline="\n")
            except OSError as exc:
                raise InputError("E_IO", f"Cannot write SVG card: {exc}", svg_path.name or ".") from exc

        output = render_markdown(report) if args.format == "markdown" else render_json(report)
        sys.stdout.write(output)
        return exit_code
    except InputError as exc:
        return _emit_error(exc)
