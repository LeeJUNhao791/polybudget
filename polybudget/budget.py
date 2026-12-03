"""Budget evaluation, Lighthouse-style 0-100 scoring, and savings prescriptions."""

from __future__ import annotations

from dataclasses import asdict, dataclass
from typing import Any

from .glb_parser import ParsedAsset
from .presets import BudgetSpec
from .texture_probe import MIB


@dataclass(frozen=True)
class Finding:
    """Single normalized budget or optimization finding."""

    category: str
    severity: str  # "error" or "warning"
    code: str
    target: str
    actual: Any
    budget: Any
    detail: str

    def to_dict(self) -> dict[str, Any]:
        return asdict(self)


@dataclass(frozen=True)
class Prescription:
    """Quantified actionable optimization prescription."""

    priority: str  # "high", "medium", "low"
    action: str
    target: str
    savings_label: str
    detail: str

    def to_dict(self) -> dict[str, Any]:
        return asdict(self)


def _ratio_score(actual: float, limit: float) -> float:
    """Map actual/limit ratio to 0..100 score (100 at <=0.7x, 75 at 1.0x, 0 at >=2.5x)."""
    if limit <= 0:
        return 100.0
    ratio = actual / limit
    if ratio <= 0.7:
        return 100.0
    if ratio <= 1.0:
        # 0.7 -> 100, 1.0 -> 75
        return 100.0 - ((ratio - 0.7) / 0.3) * 25.0
    if ratio >= 2.5:
        return 0.0
    # 1.0 -> 75, 2.5 -> 0
    return max(0.0, 75.0 - ((ratio - 1.0) / 1.5) * 75.0)


def _score_to_grade(score: int) -> str:
    if score >= 90:
        return "A"
    if score >= 80:
        return "B"
    if score >= 70:
        return "C"
    if score >= 50:
        return "D"
    return "F"


def evaluate_budget(
    asset: ParsedAsset,
    budget: BudgetSpec,
    *,
    fail_on_warning: bool = False,
) -> dict[str, Any]:
    """Evaluate a ParsedAsset against a BudgetSpec and compute score, grade, and prescriptions."""
    findings: list[Finding] = []
    prescriptions: list[Prescription] = []
    comp_sev = "error" if budget.strict_compression else "warning"

    # 1. Geometry: Triangles & Mesh compression
    if asset.triangle_count > budget.max_triangles:
        excess = asset.triangle_count - budget.max_triangles
        pct = round((excess / asset.triangle_count) * 100.0, 1)
        findings.append(
            Finding(
                category="geometry",
                severity="error",
                code="TRIANGLE_BUDGET_EXCEEDED",
                target=asset.asset_name,
                actual=asset.triangle_count,
                budget=budget.max_triangles,
                detail=(
                    f"Triangle count {asset.triangle_count:,} exceeds {budget.name} budget "
                    f"of {budget.max_triangles:,} (+{excess:,} tris)."
                ),
            )
        )
        prescriptions.append(
            Prescription(
                priority="high",
                action="Decimate mesh geometry",
                target=asset.asset_name,
                savings_label=f"-{excess:,} tris (-{pct}%)",
                detail=(
                    f"Reduce scene triangle count from {asset.triangle_count:,} to <= {budget.max_triangles:,} "
                    "using planar/quadric decimation or LODs."
                ),
            )
        )

    missing_mesh_comp = (
        asset.triangle_count > budget.mesh_compression_threshold_tris
        and not asset.has_mesh_compression
    )
    if missing_mesh_comp:
        findings.append(
            Finding(
                category="compression",
                severity=comp_sev,
                code="MISSING_MESH_COMPRESSION",
                target=asset.asset_name,
                actual="none",
                budget="KHR_draco_mesh_compression | EXT_meshopt_compression",
                detail=(
                    f"Asset has {asset.triangle_count:,} triangles (>{budget.mesh_compression_threshold_tris:,}) "
                    "without Draco or Meshopt geometry compression."
                ),
            )
        )
        prescriptions.append(
            Prescription(
                priority="medium",
                action="Enable Draco or Meshopt compression",
                target=asset.asset_name,
                savings_label="~60-85% mesh payload",
                detail=(
                    "Apply KHR_draco_mesh_compression or EXT_meshopt_compression to shrink vertex/index buffers."
                ),
            )
        )

    # 2. Draw Calls
    if asset.draw_call_estimate > budget.max_draw_calls:
        excess_dc = asset.draw_call_estimate - budget.max_draw_calls
        ideal_dc = max(1, asset.attribute_signature_count, asset.unique_materials_used)
        savable_dc = max(0, asset.draw_call_estimate - ideal_dc)
        findings.append(
            Finding(
                category="draw_calls",
                severity="error",
                code="DRAW_CALL_BUDGET_EXCEEDED",
                target=asset.asset_name,
                actual=asset.draw_call_estimate,
                budget=budget.max_draw_calls,
                detail=(
                    f"Estimated {asset.draw_call_estimate} draw calls exceed {budget.name} budget "
                    f"of {budget.max_draw_calls} ({asset.unique_materials_used} unique material(s), "
                    f"{asset.attribute_signature_count} attribute signature(s))."
                ),
            )
        )
        if savable_dc > 0:
            prescriptions.append(
                Prescription(
                    priority="high",
                    action="Merge primitives by material & vertex layout",
                    target=asset.asset_name,
                    savings_label=f"-{savable_dc} draw calls",
                    detail=(
                        f"Join fragmented primitives sharing materials/attributes to drop from "
                        f"{asset.draw_call_estimate} toward ~{ideal_dc} draw call(s)."
                    ),
                )
            )
        else:
            prescriptions.append(
                Prescription(
                    priority="high",
                    action="Atlas materials or use GPU instancing",
                    target=asset.asset_name,
                    savings_label=f"-{excess_dc}+ draw calls",
                    detail=(
                        f"Consolidate {asset.unique_materials_used} materials via texture atlasing or "
                        "EXT_mesh_gpu_instancing to meet <= {budget.max_draw_calls} draw calls."
                    ),
                )
            )

    # 3. Texture VRAM, Dimensions, VRAM Bombs, and KTX2 Compression
    if asset.total_texture_vram_mib > budget.max_texture_vram_mib:
        over_mib = round(asset.total_texture_vram_mib - budget.max_texture_vram_mib, 2)
        findings.append(
            Finding(
                category="textures",
                severity="error",
                code="VRAM_BUDGET_EXCEEDED",
                target=asset.asset_name,
                actual=asset.total_texture_vram_mib,
                budget=budget.max_texture_vram_mib,
                detail=(
                    f"Estimated decoded GPU texture VRAM is {asset.total_texture_vram_mib:.2f} MiB "
                    f"(from {round(asset.total_texture_disk_bytes / MIB, 2):.2f} MiB on disk), "
                    f"exceeding {budget.max_texture_vram_mib:.1f} MiB budget by {over_mib:.2f} MiB."
                ),
            )
        )

    uncompressed_above_thresh = [
        tex
        for tex in asset.textures
        if not tex.compressed_gpu
        and tex.width is not None
        and tex.height is not None
        and max(tex.width, tex.height) > budget.require_ktx2_above_px
    ]
    uncompressed_vram_mib = round(sum(t.decoded_vram_mib for t in uncompressed_above_thresh), 2)

    oversized_textures = [
        tex
        for tex in asset.textures
        if tex.width is not None
        and tex.height is not None
        and max(tex.width, tex.height) > budget.max_texture_dimension
    ]
    for tex in oversized_textures:
        max_side = max(tex.width or 0, tex.height or 0)
        scale = budget.max_texture_dimension / max_side
        projected_mib = round(tex.decoded_vram_mib * (scale * scale), 2)
        saved_mib = round(max(0.0, tex.decoded_vram_mib - projected_mib), 2)
        findings.append(
            Finding(
                category="textures",
                severity="error",
                code="TEXTURE_DIMENSION_EXCEEDED",
                target=tex.name,
                actual=f"{tex.width}x{tex.height}",
                budget=f"<={budget.max_texture_dimension}px",
                detail=(
                    f"Texture '{tex.name}' ({tex.width}x{tex.height}, {tex.decoded_vram_mib:.2f} MiB VRAM) "
                    f"exceeds max dimension {budget.max_texture_dimension}px."
                ),
            )
        )
        prescriptions.append(
            Prescription(
                priority="high",
                action=f"Resize texture to <= {budget.max_texture_dimension}px",
                target=tex.name,
                savings_label=f"-{saved_mib:.2f} MiB VRAM",
                detail=(
                    f"Downscale '{tex.name}' from {tex.width}x{tex.height} to "
                    f"{int(round((tex.width or 0) * scale))}x{int(round((tex.height or 0) * scale))}."
                ),
            )
        )

    for tex in asset.textures:
        if tex.vram_bomb:
            findings.append(
                Finding(
                    category="textures",
                    severity="warning",
                    code="TEXTURE_VRAM_BOMB",
                    target=tex.name,
                    actual=f"{tex.decoded_vram_mib:.2f} MiB VRAM ({tex.amplification_ratio}x disk)",
                    budget="GPU-compressed KTX2 or smaller dimensions",
                    detail=(
                        f"Texture '{tex.name}' is only {round(tex.disk_bytes / 1024, 1)} KiB on disk "
                        f"but decodes to {tex.decoded_vram_mib:.2f} MiB GPU RGBA8888 VRAM ({tex.amplification_ratio}x expansion)."
                    ),
                )
            )
        if tex.width is None or tex.height is None:
            findings.append(
                Finding(
                    category="textures",
                    severity="warning",
                    code="UNPROBED_TEXTURE",
                    target=tex.name,
                    actual=tex.detected_format,
                    budget="PNG | JPEG | WebP | KTX2",
                    detail=f"Could not probe dimensions for texture '{tex.name}': {tex.note}.",
                )
            )

    if uncompressed_above_thresh:
        est_ktx2_save = round(uncompressed_vram_mib * 0.75, 2)
        findings.append(
            Finding(
                category="compression",
                severity=comp_sev,
                code="MISSING_KTX2_COMPRESSION",
                target=asset.asset_name,
                actual=f"{len(uncompressed_above_thresh)} uncompressed texture(s)",
                budget=f"KTX2/BasisU above {budget.require_ktx2_above_px}px",
                detail=(
                    f"{len(uncompressed_above_thresh)} PNG/JPEG/WebP texture(s) exceed "
                    f"{budget.require_ktx2_above_px}px without KHR_texture_basisu (KTX2)."
                ),
            )
        )
        prescriptions.append(
            Prescription(
                priority="high" if asset.total_texture_vram_mib > budget.max_texture_vram_mib else "medium",
                action="Transcode uncompressed textures to KTX2 (BasisU UASTC/ETC1S)",
                target=f"{len(uncompressed_above_thresh)} texture(s)",
                savings_label=f"-{est_ktx2_save:.2f} MiB VRAM (~75%)",
                detail=(
                    f"Convert {len(uncompressed_above_thresh)} large PNG/JPEG/WebP image(s) "
                    f"({uncompressed_vram_mib:.2f} MiB RGBA8888) to GPU-compressed KTX2."
                ),
            )
        )

    # 4. File size, Skinning & Morph Targets
    if asset.file_size_mib > budget.max_file_size_mib:
        over_disk = round(asset.file_size_mib - budget.max_file_size_mib, 2)
        findings.append(
            Finding(
                category="payload",
                severity="error",
                code="FILE_SIZE_BUDGET_EXCEEDED",
                target=asset.asset_name,
                actual=asset.file_size_mib,
                budget=budget.max_file_size_mib,
                detail=(
                    f"Disk payload {asset.file_size_mib:.2f} MiB exceeds {budget.name} budget "
                    f"of {budget.max_file_size_mib:.1f} MiB (+{over_disk:.2f} MiB)."
                ),
            )
        )

    if asset.max_skin_joints > budget.max_skin_joints:
        findings.append(
            Finding(
                category="rigging",
                severity="error",
                code="SKIN_JOINTS_EXCEEDED",
                target=asset.asset_name,
                actual=asset.max_skin_joints,
                budget=budget.max_skin_joints,
                detail=(
                    f"Skin uses {asset.max_skin_joints} joints, exceeding {budget.max_skin_joints} "
                    "uniform-safe joint limit."
                ),
            )
        )
        prescriptions.append(
            Prescription(
                priority="medium",
                action="Prune unused skeleton joints or split skinned mesh",
                target=asset.asset_name,
                savings_label=f"-{asset.max_skin_joints - budget.max_skin_joints} joints",
                detail=f"Keep per-skin joints <= {budget.max_skin_joints} for mobile/WebGL vertex shader uniform limits.",
            )
        )

    if asset.max_morph_targets > budget.max_morph_targets:
        findings.append(
            Finding(
                category="rigging",
                severity="error",
                code="MORPH_TARGETS_EXCEEDED",
                target=asset.asset_name,
                actual=asset.max_morph_targets,
                budget=budget.max_morph_targets,
                detail=(
                    f"Primitive defines {asset.max_morph_targets} morph targets, exceeding limit "
                    f"of {budget.max_morph_targets}."
                ),
            )
        )

    # 5. Compute Lighthouse-style sub-scores (0..100) and overall weighted score
    vram_score = _ratio_score(asset.total_texture_vram_mib, budget.max_texture_vram_mib)
    if oversized_textures:
        vram_score = min(vram_score, 45.0)
    if uncompressed_above_thresh:
        vram_score = max(0.0, vram_score - 15.0)

    draw_score = _ratio_score(float(asset.draw_call_estimate), float(budget.max_draw_calls))

    geom_score = _ratio_score(float(asset.triangle_count), float(budget.max_triangles))
    if missing_mesh_comp:
        geom_score = max(0.0, geom_score - 12.0)

    payload_score = _ratio_score(asset.file_size_mib, budget.max_file_size_mib)
    if asset.max_skin_joints > budget.max_skin_joints:
        payload_score = min(payload_score, 50.0)
    if asset.max_morph_targets > budget.max_morph_targets:
        payload_score = min(payload_score, 50.0)

    weighted_score = (
        0.40 * vram_score
        + 0.25 * draw_score
        + 0.20 * geom_score
        + 0.15 * payload_score
    )
    score = int(round(max(0.0, min(100.0, weighted_score))))

    findings.sort(key=lambda f: (0 if f.severity == "error" else 1, f.category, f.code, f.target))
    error_count = sum(1 for f in findings if f.severity == "error")
    warning_count = sum(1 for f in findings if f.severity == "warning")
    failed = error_count > 0 or (fail_on_warning and warning_count > 0)

    if error_count > 0:
        score = min(score, 49 if error_count >= 2 else 69)
    elif failed:
        score = min(score, 79)

    grade = _score_to_grade(score)
    status = "fail" if failed else "pass"
    exit_code = 1 if failed else 0

    return {
        "status": status,
        "exit_code": exit_code,
        "score": score,
        "grade": grade,
        "category_scores": {
            "textures": int(round(vram_score)),
            "draw_calls": int(round(draw_score)),
            "geometry": int(round(geom_score)),
            "payload_rigging": int(round(payload_score)),
        },
        "summary": {
            "errors": error_count,
            "warnings": warning_count,
            "prescriptions": len(prescriptions),
        },
        "findings": [f.to_dict() for f in findings],
        "prescriptions": [p.to_dict() for p in prescriptions],
    }
