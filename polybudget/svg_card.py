"""Deterministic Lighthouse-style SVG budget card renderer."""

from __future__ import annotations

import html
from typing import Any


def _esc(value: Any) -> str:
    return html.escape(str(value), quote=True)


def _bar_geometry(actual: float, limit: float, max_width: int = 230) -> tuple[int, str]:
    if limit <= 0:
        return 0, "#22c55e"
    ratio = actual / limit
    width = int(round(min(1.0, max(0.04 if actual > 0 else 0.0, ratio)) * max_width))
    if ratio > 1.0:
        color = "#ef4444"
    elif ratio > 0.8:
        color = "#f59e0b"
    else:
        color = "#22c55e"
    return width, color


def _grade_colors(grade: str, status: str) -> tuple[str, str, str]:
    if status == "fail" or grade in ("D", "F"):
        return "#450a0a", "#ef4444", "#fecaca"
    if grade == "C":
        return "#422006", "#f59e0b", "#fde68a"
    return "#052e16", "#22c55e", "#86efac"


def render_budget_card_svg(report: dict[str, Any]) -> str:
    """Render deterministic Lighthouse-style PASS/FAIL SVG budget card."""
    metrics = report["metrics"]
    budget = report["budget"]
    status = str(report["status"])
    score = int(report["score"])
    grade = str(report["grade"])
    warnings = int(report["summary"]["warnings"])

    if status == "pass" and warnings > 0:
        status_label = "PASS (WARN)"
        pill_bg, pill_stroke, pill_fg = "#422006", "#d97706", "#fde68a"
    elif status == "pass":
        status_label = "PASS"
        pill_bg, pill_stroke, pill_fg = "#052e16", "#16a34a", "#86efac"
    else:
        status_label = "FAIL"
        pill_bg, pill_stroke, pill_fg = "#450a0a", "#dc2626", "#fca5a5"

    g_fill, g_stroke, g_fg = _grade_colors(grade, status)

    asset_name = str(report["asset_name"])[:38]
    preset_name = str(budget["name"])[:24]
    short_sha = str(report["asset_sha256"])[:16]

    dc_w, dc_col = _bar_geometry(metrics["draw_call_estimate"], budget["max_draw_calls"])
    vram_w, vram_col = _bar_geometry(metrics["total_texture_vram_mib"], budget["max_texture_vram_mib"])
    tri_w, tri_col = _bar_geometry(metrics["triangle_count"], budget["max_triangles"])

    draco_on = bool(metrics["has_mesh_compression"])
    ktx2_on = bool(metrics["has_ktx2_basisu"])
    draco_bg, draco_stroke, draco_fg = ("#052e16", "#16a34a", "#86efac") if draco_on else ("#1e293b", "#475569", "#94a3b8")
    ktx2_bg, ktx2_stroke, ktx2_fg = ("#052e16", "#16a34a", "#86efac") if ktx2_on else ("#1e293b", "#475569", "#94a3b8")
    draco_txt = "MESH COMP: ON" if draco_on else "MESH COMP: NONE"
    ktx2_txt = "KTX2: ON" if ktx2_on else "KTX2: NONE"

    top_rx = "All budgets satisfied."
    if report["prescriptions"]:
        first_p = report["prescriptions"][0]
        top_rx = f"{first_p['action']} ({first_p['savings_label']})"
    top_rx = top_rx[:68]

    return f"""<svg xmlns="http://www.w3.org/2000/svg" width="680" height="260" viewBox="0 0 680 260" role="img" aria-labelledby="pb-title pb-desc">
  <title id="pb-title">PolyBudget Card: {_esc(asset_name)} (Grade {_esc(grade)}, {_esc(score)}/100, {_esc(status_label)})</title>
  <desc id="pb-desc">Preset {_esc(preset_name)}; draw calls {_esc(metrics['draw_call_estimate'])}/{_esc(budget['max_draw_calls'])}; decoded VRAM {_esc(metrics['total_texture_vram_mib'])}/{_esc(budget['max_texture_vram_mib'])} MiB; triangles {_esc(metrics['triangle_count'])}/{_esc(budget['max_triangles'])}.</desc>
  <rect width="680" height="260" rx="14" fill="#0f172a"/>
  <rect x="8" y="8" width="664" height="244" rx="11" fill="#111827" stroke="#1e293b" stroke-width="1.5"/>

  <!-- Header -->
  <text x="26" y="36" font-family="ui-sans-serif, system-ui, sans-serif" font-size="13" font-weight="700" fill="#7dd3fc">POLYBUDGET &#183; {_esc(preset_name)}</text>
  <text x="26" y="58" font-family="ui-sans-serif, system-ui, sans-serif" font-size="18" font-weight="700" fill="#f8fafc">{_esc(asset_name)}</text>
  <rect x="526" y="22" width="128" height="28" rx="14" fill="{pill_bg}" stroke="{pill_stroke}" stroke-width="1.2"/>
  <text x="590" y="40" text-anchor="middle" font-family="ui-monospace, Menlo, Consolas, monospace" font-size="12" font-weight="700" fill="{pill_fg}">{_esc(status_label)}</text>

  <!-- Lighthouse Grade Ring -->
  <circle cx="74" cy="134" r="42" fill="{g_fill}" stroke="{g_stroke}" stroke-width="3.5"/>
  <text x="74" y="138" text-anchor="middle" font-family="ui-sans-serif, system-ui, sans-serif" font-size="30" font-weight="800" fill="{g_fg}">{_esc(grade)}</text>
  <text x="74" y="158" text-anchor="middle" font-family="ui-monospace, Menlo, Consolas, monospace" font-size="11.5" font-weight="700" fill="#e2e8f0">{_esc(score)}/100</text>

  <!-- Metric Bars -->
  <text x="142" y="96" font-family="ui-sans-serif, system-ui, sans-serif" font-size="12" font-weight="700" fill="#cbd5e1">Decoded VRAM</text>
  <rect x="250" y="85" width="230" height="12" rx="6" fill="#1e293b"/>
  <rect x="250" y="85" width="{vram_w}" height="12" rx="6" fill="{vram_col}"/>
  <text x="652" y="95" text-anchor="end" font-family="ui-monospace, Menlo, Consolas, monospace" font-size="11.5" fill="#e2e8f0">{_esc(metrics['total_texture_vram_mib'])} / {_esc(budget['max_texture_vram_mib'])} MiB</text>

  <text x="142" y="128" font-family="ui-sans-serif, system-ui, sans-serif" font-size="12" font-weight="700" fill="#cbd5e1">Draw Calls</text>
  <rect x="250" y="117" width="230" height="12" rx="6" fill="#1e293b"/>
  <rect x="250" y="117" width="{dc_w}" height="12" rx="6" fill="{dc_col}"/>
  <text x="652" y="127" text-anchor="end" font-family="ui-monospace, Menlo, Consolas, monospace" font-size="11.5" fill="#e2e8f0">{_esc(metrics['draw_call_estimate'])} / {_esc(budget['max_draw_calls'])}</text>

  <text x="142" y="160" font-family="ui-sans-serif, system-ui, sans-serif" font-size="12" font-weight="700" fill="#cbd5e1">Triangles</text>
  <rect x="250" y="149" width="230" height="12" rx="6" fill="#1e293b"/>
  <rect x="250" y="149" width="{tri_w}" height="12" rx="6" fill="{tri_col}"/>
  <text x="652" y="159" text-anchor="end" font-family="ui-monospace, Menlo, Consolas, monospace" font-size="11.5" fill="#e2e8f0">{_esc(f"{metrics['triangle_count']:,}")} / {_esc(f"{budget['max_triangles']:,}")}</text>

  <!-- Compression Chips -->
  <rect x="142" y="176" width="136" height="24" rx="6" fill="{draco_bg}" stroke="{draco_stroke}" stroke-width="1"/>
  <text x="210" y="192" text-anchor="middle" font-family="ui-monospace, Menlo, Consolas, monospace" font-size="11" font-weight="700" fill="{draco_fg}">{_esc(draco_txt)}</text>

  <rect x="288" y="176" width="112" height="24" rx="6" fill="{ktx2_bg}" stroke="{ktx2_stroke}" stroke-width="1"/>
  <text x="344" y="192" text-anchor="middle" font-family="ui-monospace, Menlo, Consolas, monospace" font-size="11" font-weight="700" fill="{ktx2_fg}">{_esc(ktx2_txt)}</text>

  <text x="652" y="192" text-anchor="end" font-family="ui-monospace, Menlo, Consolas, monospace" font-size="10.5" fill="#94a3b8">sha256:{_esc(short_sha)}</text>

  <!-- Footer Prescription -->
  <line x1="26" y1="214" x2="654" y2="214" stroke="#1e293b"/>
  <text x="26" y="236" font-family="ui-monospace, Menlo, Consolas, monospace" font-size="11" fill="#93c5fd">Next: {_esc(top_rx)}</text>
</svg>
"""
