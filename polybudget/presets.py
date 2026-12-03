"""Built-in device budget presets and strict custom budget JSON loading."""

from __future__ import annotations

from dataclasses import asdict, dataclass
from pathlib import Path
from typing import Any

from .errors import InputError, bounded_read_bytes, parse_strict_json


MAX_BUDGET_JSON_BYTES = 256 * 1024
DEFAULT_PRESET = "mobile-web"


@dataclass(frozen=True)
class BudgetSpec:
    """Quantitative 3D asset performance budget for CI evaluation."""

    name: str
    description: str
    max_triangles: int
    max_draw_calls: int
    max_texture_vram_mib: float
    max_texture_dimension: int
    max_file_size_mib: float
    max_skin_joints: int
    max_morph_targets: int
    mesh_compression_threshold_tris: int
    require_ktx2_above_px: int
    strict_compression: bool = False

    def to_dict(self) -> dict[str, Any]:
        return asdict(self)


PRESETS: dict[str, BudgetSpec] = {
    "mobile-web": BudgetSpec(
        name="mobile-web",
        description="Mobile Safari/Chrome WebGL & <model-viewer> budget",
        max_triangles=100_000,
        max_draw_calls=25,
        max_texture_vram_mib=48.0,
        max_texture_dimension=2048,
        max_file_size_mib=15.0,
        max_skin_joints=64,
        max_morph_targets=8,
        mesh_compression_threshold_tris=10_000,
        require_ktx2_above_px=512,
        strict_compression=False,
    ),
    "android-xr": BudgetSpec(
        name="android-xr",
        description="Standalone XR headset (Android XR / Quest) 72-90Hz budget",
        max_triangles=75_000,
        max_draw_calls=15,
        max_texture_vram_mib=32.0,
        max_texture_dimension=2048,
        max_file_size_mib=12.0,
        max_skin_joints=64,
        max_morph_targets=4,
        mesh_compression_threshold_tris=5_000,
        require_ktx2_above_px=512,
        strict_compression=False,
    ),
    "ecommerce-viewer": BudgetSpec(
        name="ecommerce-viewer",
        description="Desktop + high-DPI product configurator viewer budget",
        max_triangles=250_000,
        max_draw_calls=40,
        max_texture_vram_mib=96.0,
        max_texture_dimension=2048,
        max_file_size_mib=25.0,
        max_skin_joints=128,
        max_morph_targets=16,
        mesh_compression_threshold_tris=25_000,
        require_ktx2_above_px=1024,
        strict_compression=False,
    ),
    "strict-60fps": BudgetSpec(
        name="strict-60fps",
        description="Multi-object real-time scene & instanced game asset budget",
        max_triangles=30_000,
        max_draw_calls=8,
        max_texture_vram_mib=16.0,
        max_texture_dimension=1024,
        max_file_size_mib=5.0,
        max_skin_joints=32,
        max_morph_targets=4,
        mesh_compression_threshold_tris=2_000,
        require_ktx2_above_px=256,
        strict_compression=True,
    ),
}

PRESET_NAMES = tuple(PRESETS.keys())

_INT_FIELDS = (
    "max_triangles",
    "max_draw_calls",
    "max_texture_dimension",
    "max_skin_joints",
    "max_morph_targets",
    "mesh_compression_threshold_tris",
    "require_ktx2_above_px",
)
_FLOAT_FIELDS = ("max_texture_vram_mib", "max_file_size_mib")
_BOOL_FIELDS = ("strict_compression",)
_STR_FIELDS = ("name", "description")
_ALLOWED_BUDGET_KEYS = set(_INT_FIELDS + _FLOAT_FIELDS + _BOOL_FIELDS + _STR_FIELDS)


def get_preset(name: str) -> BudgetSpec:
    """Return a built-in preset by name or raise InputError(E_ARGUMENT)."""
    if name not in PRESETS:
        raise InputError(
            "E_ARGUMENT",
            f"Unknown preset '{name}'; choose one of {', '.join(PRESET_NAMES)}.",
            "--preset",
        )
    return PRESETS[name]


def load_budget_spec(preset_name: str, budget_path: Path | None) -> BudgetSpec:
    """Load a preset and optionally merge validated overrides from a JSON budget file."""
    base = get_preset(preset_name)
    if budget_path is None:
        return base

    label = budget_path.name or "budget.json"
    raw = bounded_read_bytes(budget_path, MAX_BUDGET_JSON_BYTES, label)
    data = parse_strict_json(raw, label)
    if not isinstance(data, dict):
        raise InputError("E_SCHEMA", "Budget file root must be a JSON object.", label)

    unknown = sorted(set(data.keys()) - _ALLOWED_BUDGET_KEYS)
    if unknown:
        raise InputError(
            "E_SCHEMA",
            f"Unsupported budget field(s): {', '.join(unknown)}.",
            label,
        )

    merged = base.to_dict()
    if "name" not in data:
        merged["name"] = f"{base.name}+custom"

    for key, value in data.items():
        if key in _INT_FIELDS:
            if type(value) is not int or value < 0:
                raise InputError("E_SCHEMA", f"Budget field '{key}' must be a non-negative integer.", label)
            if key in ("max_triangles", "max_draw_calls", "max_texture_dimension") and value == 0:
                raise InputError("E_SCHEMA", f"Budget field '{key}' must be >= 1.", label)
            merged[key] = value
        elif key in _FLOAT_FIELDS:
            if type(value) not in (int, float) or value <= 0:
                raise InputError("E_SCHEMA", f"Budget field '{key}' must be a positive number.", label)
            merged[key] = float(value)
        elif key in _BOOL_FIELDS:
            if type(value) is not bool:
                raise InputError("E_SCHEMA", f"Budget field '{key}' must be a boolean.", label)
            merged[key] = value
        elif key in _STR_FIELDS:
            if not isinstance(value, str) or not value.strip():
                raise InputError("E_SCHEMA", f"Budget field '{key}' must be a non-empty string.", label)
            merged[key] = value.strip()[:80]

    return BudgetSpec(**merged)
