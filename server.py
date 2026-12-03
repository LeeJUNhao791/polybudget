"""Optional strictly read-only MCP adapter exposing static PolyBudget audits."""

from __future__ import annotations

from dataclasses import dataclass
import json
import os
from pathlib import Path
import subprocess
import sys
from typing import Any

from mcp.server import MCPServer
from mcp.server.mcpserver.exceptions import ToolError
from mcp.types import ToolAnnotations


REPO_ROOT = Path(__file__).resolve().parent
ALLOWED_PRESETS = ("mobile-web", "android-xr", "ecommerce-viewer", "strict-60fps")
mcp = MCPServer("polybudget")


@dataclass
class PolyBudgetAuditResult:
    """Result returned by the read-only PolyBudget MCP tool."""

    exit_code: int
    report: dict[str, Any]


@mcp.tool(annotations=ToolAnnotations(read_only_hint=True, open_world_hint=False))
def polybudget_audit(asset_path: str, preset: str = "mobile-web") -> PolyBudgetAuditResult:
    """Evaluate a local .glb or .gltf 3D asset against a PolyBudget device preset.

    Strictly read-only: never modifies assets, never writes output files,
    never launches a GPU, and never performs network requests.
    """
    if preset not in ALLOWED_PRESETS:
        raise ToolError(f"Unsupported preset '{preset}'; choose one of {', '.join(ALLOWED_PRESETS)}.")
    if not isinstance(asset_path, str) or not asset_path.strip() or "\x00" in asset_path:
        raise ToolError("asset_path must be a nonempty path string without NUL bytes.")

    env = dict(os.environ)
    existing_pp = env.get("PYTHONPATH", "")
    env["PYTHONPATH"] = (
        f"{REPO_ROOT}{os.pathsep}{existing_pp}" if existing_pp else str(REPO_ROOT)
    )

    command = [
        sys.executable,
        "-B",
        "-m",
        "polybudget",
        "check",
        "--preset",
        preset,
        "--format",
        "json",
        "--",
        asset_path,
    ]
    try:
        completed = subprocess.run(
            command,
            cwd=str(REPO_ROOT),
            env=env,
            stdin=subprocess.DEVNULL,
            capture_output=True,
            timeout=60,
        )
    except (OSError, subprocess.TimeoutExpired) as exc:
        raise ToolError(f"PolyBudget audit did not finish: {exc}") from exc

    if completed.returncode == 2:
        stderr_text = completed.stderr.decode("utf-8", errors="replace").strip()
        try:
            err_payload = json.loads(stderr_text)
            err = err_payload.get("error", {})
            raise ToolError(f"[{err.get('code', 'E_INPUT')}] {err.get('message', stderr_text)}")
        except (ValueError, AttributeError) as exc:
            raise ToolError(f"Invalid PolyBudget input: {stderr_text[:500]}") from exc

    try:
        report = json.loads(completed.stdout.decode("utf-8"))
    except (ValueError, UnicodeDecodeError) as exc:
        raise ToolError("PolyBudget returned invalid JSON output.") from exc

    if not isinstance(report, dict) or completed.returncode not in (0, 1) or report.get("exit_code") != completed.returncode:
        raise ToolError("Unexpected PolyBudget audit response.")

    return PolyBudgetAuditResult(exit_code=completed.returncode, report=report)


if __name__ == "__main__":  # pragma: no cover
    mcp.run(transport="stdio")
