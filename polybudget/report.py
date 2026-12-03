"""Deterministic JSON, Markdown, zero-script CSP-hardened HTML, and SVG report output."""

from __future__ import annotations

import html
import json
from pathlib import Path
from typing import Any

from .svg_card import render_budget_card_svg


def _esc(value: Any) -> str:
    return html.escape(str(value), quote=True)


def _md_cell(value: Any) -> str:
    return html.escape(str(value)).replace("|", "&#124;").replace("\n", " ")


def render_json(report: dict[str, Any]) -> str:
    """Render deterministic ASCII-escaped JSON report."""
    return json.dumps(report, indent=2, ensure_ascii=True) + "\n"


def render_markdown(report: dict[str, Any]) -> str:
    """Render deterministic Markdown audit report."""
    m = report["metrics"]
    b = report["budget"]
    summary = report["summary"]

    lines = [
        f"# PolyBudget Audit: `{_md_cell(report['asset_name'])}`",
        "",
        f"- Status: **{report['status'].upper()}** (exit `{report['exit_code']}`)",
        f"- Lighthouse Score: **{report['score']}/100** (Grade **{report['grade']}**)",
        f"- Preset: `{_md_cell(b['name'])}`",
        f"- Asset SHA-256: `{report['asset_sha256']}`",
        f"- Findings: `{summary['errors']}` error(s), `{summary['warnings']}` warning(s)",
        "",
        "## Metrics vs Budget",
        "",
        "| Metric | Actual | Budget |",
        "| --- | ---: | ---: |",
        f"| Triangles | {m['triangle_count']:,} | {b['max_triangles']:,} |",
        f"| Draw Calls (est.) | {m['draw_call_estimate']} | {b['max_draw_calls']} |",
        f"| Decoded Texture VRAM | {m['total_texture_vram_mib']:.2f} MiB | {b['max_texture_vram_mib']:.1f} MiB |",
        f"| Max Texture Dimension | {m['max_texture_dimension']} px | {b['max_texture_dimension']} px |",
        f"| Disk Payload | {m['file_size_mib']:.2f} MiB | {b['max_file_size_mib']:.1f} MiB |",
        f"| Skin Joints (max) | {m['max_skin_joints']} | {b['max_skin_joints']} |",
        f"| Morph Targets (max) | {m['max_morph_targets']} | {b['max_morph_targets']} |",
        f"| Mesh Compression | {'Draco/Meshopt' if m['has_mesh_compression'] else 'None'} | Required > {b['mesh_compression_threshold_tris']:,} tris |",
        f"| KTX2 / BasisU | {'Yes' if m['has_ktx2_basisu'] else 'No'} | Required > {b['require_ktx2_above_px']} px |",
        "",
        "## Findings",
        "",
    ]

    if not report["findings"]:
        lines.append("None.")
    else:
        lines.extend(
            [
                "| Severity | Category | Code | Target | Actual | Budget | Detail |",
                "| --- | --- | --- | --- | --- | --- | --- |",
            ]
        )
        for item in report["findings"]:
            row = (
                _md_cell(item["severity"]),
                _md_cell(item["category"]),
                _md_cell(item["code"]),
                _md_cell(item["target"]),
                _md_cell(item["actual"]),
                _md_cell(item["budget"]),
                _md_cell(item["detail"]),
            )
            lines.append("| " + " | ".join(row) + " |")

    lines.extend(["", "## Actionable Savings Prescriptions", ""])
    if not report["prescriptions"]:
        lines.append("None. Asset is within all configured thresholds.")
    else:
        lines.extend(
            [
                "| Priority | Action | Target | Estimated Savings | Detail |",
                "| --- | --- | --- | --- | --- |",
            ]
        )
        for rx in report["prescriptions"]:
            row = (
                _md_cell(rx["priority"]),
                _md_cell(rx["action"]),
                _md_cell(rx["target"]),
                _md_cell(rx["savings_label"]),
                _md_cell(rx["detail"]),
            )
            lines.append("| " + " | ".join(row) + " |")

    lines.extend(["", "## Texture Breakdown", ""])
    if not report["textures"]:
        lines.append("No embedded or local textures.")
    else:
        lines.extend(
            [
                "| # | Name | Format | Dimensions | Disk KiB | Decoded VRAM MiB | Ratio | GPU Compressed |",
                "| ---: | --- | --- | --- | ---: | ---: | ---: | --- |",
            ]
        )
        for tex in report["textures"]:
            dims = f"{tex['width']}x{tex['height']}" if tex["width"] and tex["height"] else "unknown"
            row = (
                _md_cell(tex["index"]),
                _md_cell(tex["name"]),
                _md_cell(tex["detected_format"]),
                _md_cell(dims),
                f"{tex['disk_bytes'] / 1024:.1f}",
                f"{tex['decoded_vram_mib']:.2f}",
                f"{tex['amplification_ratio']:.1f}x",
                "yes" if tex["compressed_gpu"] else "no",
            )
            lines.append("| " + " | ".join(row) + " |")

    lines.extend(["", "## Scope & Limitations", ""])
    for note in report["limitations"]:
        lines.append(f"- {note}")

    return "\n".join(lines) + "\n"


def render_html(report: dict[str, Any]) -> str:
    """Render deterministic zero-script CSP-hardened static HTML5 report."""
    m = report["metrics"]
    b = report["budget"]
    summary = report["summary"]
    passed = report["status"] == "pass"

    badge_bg = "#064e3b" if passed else "#7f1d1d"
    badge_fg = "#a7f3d0" if passed else "#fecaca"
    badge_border = "#10b981" if passed else "#ef4444"
    status_label = "PASS (WITH WARNINGS)" if (passed and summary["warnings"] > 0) else ("PASS" if passed else "FAIL")

    cat = report["category_scores"]
    cards_html = (
        f'<div class="card"><div class="card-title">LIGHTHOUSE GRADE</div>'
        f'<div class="card-val">{_esc(report["grade"])} &middot; {_esc(report["score"])}/100</div></div>'
        f'<div class="card"><div class="card-title">TEXTURES &amp; VRAM</div><div class="card-val">{_esc(cat["textures"])}/100</div></div>'
        f'<div class="card"><div class="card-title">DRAW CALLS</div><div class="card-val">{_esc(cat["draw_calls"])}/100</div></div>'
        f'<div class="card"><div class="card-title">GEOMETRY</div><div class="card-val">{_esc(cat["geometry"])}/100</div></div>'
        f'<div class="card"><div class="card-title">PAYLOAD &amp; RIG</div><div class="card-val">{_esc(cat["payload_rigging"])}/100</div></div>'
    )

    if report["findings"]:
        f_rows = "\n".join(
            "<tr>"
            f"<td><span class=\"sev {_esc(f['severity'])}\">{_esc(f['severity'])}</span></td>"
            f"<td>{_esc(f['category'])}</td>"
            f"<td><code>{_esc(f['code'])}</code></td>"
            f"<td><code>{_esc(f['target'])}</code></td>"
            f"<td>{_esc(f['actual'])}</td>"
            f"<td>{_esc(f['budget'])}</td>"
            f"<td>{_esc(f['detail'])}</td>"
            "</tr>"
            for f in report["findings"]
        )
        findings_html = (
            "<table><thead><tr><th>Severity</th><th>Category</th><th>Code</th>"
            "<th>Target</th><th>Actual</th><th>Budget</th><th>Detail</th></tr></thead>"
            f"<tbody>{f_rows}</tbody></table>"
        )
    else:
        findings_html = '<p class="empty">No budget violations or warnings.</p>'

    if report["prescriptions"]:
        rx_rows = "\n".join(
            "<tr>"
            f"<td><span class=\"sev {_esc(r['priority'])}\">{_esc(r['priority'])}</span></td>"
            f"<td><strong>{_esc(r['action'])}</strong></td>"
            f"<td><code>{_esc(r['target'])}</code></td>"
            f"<td><code>{_esc(r['savings_label'])}</code></td>"
            f"<td>{_esc(r['detail'])}</td>"
            "</tr>"
            for r in report["prescriptions"]
        )
        prescriptions_html = (
            "<table><thead><tr><th>Priority</th><th>Action</th><th>Target</th>"
            "<th>Estimated Savings</th><th>Detail</th></tr></thead>"
            f"<tbody>{rx_rows}</tbody></table>"
        )
    else:
        prescriptions_html = '<p class="empty">No optimizations required for this preset.</p>'

    if report["textures"]:
        t_rows_list: list[str] = []
        for t in report["textures"]:
            dims = f"{t['width']}x{t['height']}" if t["width"] and t["height"] else "unknown"
            disk_kib = f"{t['disk_bytes'] / 1024:.1f} KiB"
            vram_mib = f"{t['decoded_vram_mib']:.2f} MiB"
            ratio_str = f"{t['amplification_ratio']:.1f}x"
            comp_str = "yes" if t["compressed_gpu"] else "no"
            t_rows_list.append(
                "<tr>"
                f"<td>{_esc(t['index'])}</td>"
                f"<td><code>{_esc(t['name'])}</code></td>"
                f"<td>{_esc(t['detected_format'])}</td>"
                f"<td>{_esc(dims)}</td>"
                f"<td>{_esc(disk_kib)}</td>"
                f"<td>{_esc(vram_mib)}</td>"
                f"<td>{_esc(ratio_str)}</td>"
                f"<td>{_esc(comp_str)}</td>"
                "</tr>"
            )
        t_rows = "\n".join(t_rows_list)
        textures_html = (
            "<table><thead><tr><th>#</th><th>Name</th><th>Format</th><th>Dimensions</th>"
            "<th>Disk</th><th>Decoded VRAM</th><th>Ratio</th><th>GPU Comp</th></tr></thead>"
            f"<tbody>{t_rows}</tbody></table>"
        )
    else:
        textures_html = '<p class="empty">No textures present in asset.</p>'

    lim_items = "\n".join(f"<li>{_esc(note)}</li>" for note in report["limitations"])

    return f"""<!DOCTYPE html>
<html lang="en">
<head>
<meta charset="utf-8">
<meta name="viewport" content="width=device-width, initial-scale=1">
<meta http-equiv="Content-Security-Policy" content="default-src 'none'; style-src 'unsafe-inline'; img-src 'self' data:;">
<title>PolyBudget Audit - {_esc(report['asset_name'])}</title>
<style>
  body {{ font-family: system-ui, -apple-system, Segoe UI, Roboto, sans-serif; margin: 0; background: #0f172a; color: #e2e8f0; line-height: 1.5; }}
  .wrap {{ max-width: 1100px; margin: 0 auto; padding: 24px; }}
  .hero {{ background: #1e293b; border: 1px solid #334155; border-radius: 12px; padding: 20px 24px; display: flex; justify-content: space-between; align-items: center; gap: 16px; flex-wrap: wrap; }}
  .hero h1 {{ margin: 0 0 6px 0; font-size: 22px; color: #f8fafc; }}
  .meta {{ font-size: 13px; color: #94a3b8; font-family: ui-monospace, SFMono-Regular, Menlo, Consolas, monospace; }}
  .status-badge {{ padding: 8px 16px; border-radius: 999px; font-weight: 700; font-size: 14px; background: {badge_bg}; color: {badge_fg}; border: 1.5px solid {badge_border}; }}
  .grid {{ display: grid; grid-template-columns: repeat(auto-fit, minmax(170px, 1fr)); gap: 12px; margin: 20px 0; }}
  .card {{ background: #111827; border: 1px solid #334155; border-radius: 10px; padding: 14px; }}
  .card-title {{ font-size: 11px; color: #94a3b8; font-weight: 700; margin-bottom: 6px; letter-spacing: 0.05em; }}
  .card-val {{ font-size: 18px; color: #f8fafc; font-weight: 700; font-family: ui-monospace, monospace; }}
  section {{ background: #111827; border: 1px solid #1e293b; border-radius: 10px; padding: 18px 20px; margin-bottom: 18px; }}
  h2 {{ margin: 0 0 12px 0; font-size: 16px; color: #f8fafc; }}
  table {{ width: 100%; border-collapse: collapse; font-size: 13px; }}
  th, td {{ text-align: left; padding: 8px 10px; border-bottom: 1px solid #1e293b; vertical-align: top; word-break: break-word; }}
  th {{ color: #94a3b8; font-size: 12px; text-transform: uppercase; }}
  code {{ font-family: ui-monospace, SFMono-Regular, Menlo, Consolas, monospace; font-size: 12px; color: #7dd3fc; }}
  .sev {{ font-weight: 700; text-transform: uppercase; font-size: 11px; padding: 2px 6px; border-radius: 4px; }}
  .sev.error, .sev.high {{ background: #7f1d1d; color: #fecaca; }}
  .sev.warning, .sev.medium {{ background: #78350f; color: #fde68a; }}
  .sev.low {{ background: #1e293b; color: #93c5fd; }}
  .empty {{ color: #94a3b8; margin: 0; }}
  ul {{ margin: 0; padding-left: 20px; color: #cbd5e1; font-size: 13px; }}
</style>
</head>
<body>
<div class="wrap">
  <div class="hero">
    <div>
      <h1>PolyBudget Audit &middot; {_esc(report['asset_name'])}</h1>
      <div class="meta">preset={_esc(b['name'])} &middot; format={_esc(report['asset_format'])} &middot; sha256={_esc(report['asset_sha256'])}</div>
      <div class="meta">triangles={_esc(f"{m['triangle_count']:,}")}/{_esc(f"{b['max_triangles']:,}")} &middot; draw_calls={_esc(m['draw_call_estimate'])}/{_esc(b['max_draw_calls'])} &middot; vram={_esc(f"{m['total_texture_vram_mib']:.2f}")}/{_esc(f"{b['max_texture_vram_mib']:.1f}")} MiB</div>
    </div>
    <div class="status-badge">{_esc(status_label)} &middot; {_esc(report['grade'])} ({_esc(report['score'])}/100)</div>
  </div>

  <div class="grid">
    {cards_html}
  </div>

  <section>
    <h2>Findings ({_esc(summary['errors'])} error, {_esc(summary['warnings'])} warning)</h2>
    {findings_html}
  </section>

  <section>
    <h2>Actionable Savings Prescriptions</h2>
    {prescriptions_html}
  </section>

  <section>
    <h2>Texture Breakdown</h2>
    {textures_html}
  </section>

  <section>
    <h2>Scope &amp; Limitations</h2>
    <ul>{lim_items}</ul>
  </section>
</div>
</body>
</html>
"""


def write_report_bundle(out_dir: Path, report: dict[str, Any]) -> None:
    """Create new directory `out_dir` and write deterministic report artifacts."""
    out_dir.mkdir(parents=False, exist_ok=False)
    (out_dir / "report.json").write_text(render_json(report), encoding="utf-8", newline="\n")
    (out_dir / "report.md").write_text(render_markdown(report), encoding="utf-8", newline="\n")
    (out_dir / "report.html").write_text(render_html(report), encoding="utf-8", newline="\n")
    (out_dir / "budget-card.svg").write_text(render_budget_card_svg(report), encoding="utf-8", newline="\n")
