"""Configuration loading, validation, and dataclass definitions."""

from __future__ import annotations

import json
import os
from dataclasses import dataclass, field, asdict
from typing import Dict, List, Optional


@dataclass
class LimbConfig:
    """Describes the controls and bones for one IK/FK limb."""

    label: str
    fk_controls: List[str]
    ik_control: str
    pole_control: str
    ikfk_switch_control: str
    bones: List[str]
    ik_value: float = 1.0
    fk_value: float = 0.0
    pole_offset: float = 50.0
    # Control types: world_transform, euler_transform, transform,
    #   transform_no_scale, position, vector, rotator
    fk_control_type: str = "world_transform"
    ik_control_type: str = "world_transform"
    pole_control_type: str = "vector"
    # Switch type: float, bool, int
    switch_type: str = "bool"
    # Quaternion [x, y, z, w] applied in bone-local space to convert bone
    # rotation to IK control rotation: ik_rot = bone_rot * delta_quat
    # Use [0, 0, 0, 1] for identity (no offset).
    ik_rotation_offset: List[float] = field(default_factory=lambda: [0.0, 0.0, 0.0, 1.0])


@dataclass
class SnapperConfig:
    """Top-level configuration holding all limb mappings."""

    limbs: Dict[str, LimbConfig] = field(default_factory=dict)
    source_path: Optional[str] = None


# ---------------------------------------------------------------------------
# Validation
# ---------------------------------------------------------------------------

_REQUIRED_LIMB_FIELDS = {
    "label", "fk_controls", "ik_control", "pole_control",
    "ikfk_switch_control", "bones",
}


def validate_limb(key: str, data: dict) -> List[str]:
    """Return a list of human-readable error strings (empty == valid)."""
    errors: List[str] = []
    for f in _REQUIRED_LIMB_FIELDS:
        if f not in data:
            errors.append(f"Limb '{key}': missing required field '{f}'")

    if "fk_controls" in data and not isinstance(data["fk_controls"], list):
        errors.append(f"Limb '{key}': 'fk_controls' must be a list")
    if "bones" in data and not isinstance(data["bones"], list):
        errors.append(f"Limb '{key}': 'bones' must be a list")

    fk = data.get("fk_controls", [])
    bones = data.get("bones", [])
    if isinstance(fk, list) and isinstance(bones, list) and len(fk) != len(bones):
        errors.append(
            f"Limb '{key}': fk_controls ({len(fk)}) and bones ({len(bones)}) "
            f"must have the same length"
        )
    return errors


def validate_config(data: dict) -> List[str]:
    """Validate raw JSON dict.  Returns list of errors (empty == valid)."""
    errors: List[str] = []
    if "limbs" not in data:
        errors.append("Top-level 'limbs' key is missing")
        return errors
    if not isinstance(data["limbs"], dict):
        errors.append("'limbs' must be a dict")
        return errors
    for key, limb_data in data["limbs"].items():
        errors.extend(validate_limb(key, limb_data))
    return errors


# ---------------------------------------------------------------------------
# Load / Save
# ---------------------------------------------------------------------------

def load_config(path: str) -> SnapperConfig:
    """Load and validate a config JSON file.  Raises ValueError on errors."""
    with open(path, "r", encoding="utf-8") as fh:
        data = json.load(fh)

    errors = validate_config(data)
    if errors:
        raise ValueError(
            "Config validation failed:\n  " + "\n  ".join(errors)
        )

    limbs: Dict[str, LimbConfig] = {}
    for key, ld in data["limbs"].items():
        limbs[key] = LimbConfig(
            label=ld["label"],
            fk_controls=list(ld["fk_controls"]),
            ik_control=ld["ik_control"],
            pole_control=ld["pole_control"],
            ikfk_switch_control=ld["ikfk_switch_control"],
            bones=list(ld["bones"]),
            ik_value=float(ld.get("ik_value", 1.0)),
            fk_value=float(ld.get("fk_value", 0.0)),
            pole_offset=float(ld.get("pole_offset", 50.0)),
            fk_control_type=ld.get("fk_control_type", "euler_transform"),
            ik_control_type=ld.get("ik_control_type", "euler_transform"),
            pole_control_type=ld.get("pole_control_type", "euler_transform"),
            switch_type=ld.get("switch_type", "float"),
            ik_rotation_offset=ld.get("ik_rotation_offset", [0.0, 0.0, 0.0]),
        )

    cfg = SnapperConfig(limbs=limbs, source_path=os.path.abspath(path))
    return cfg


def save_config(cfg: SnapperConfig, path: Optional[str] = None) -> None:
    """Serialise *cfg* back to JSON."""
    path = path or cfg.source_path
    if not path:
        raise ValueError("No path specified and config has no source_path")

    out: dict = {"limbs": {}}
    for key, limb in cfg.limbs.items():
        d = asdict(limb)
        out["limbs"][key] = d

    with open(path, "w", encoding="utf-8") as fh:
        json.dump(out, fh, indent=4)


def default_config_path() -> str:
    """Return the path to the shipped limb_config.json next to this package."""
    pkg_dir = os.path.dirname(os.path.abspath(__file__))
    return os.path.join(os.path.dirname(pkg_dir), "limb_config.json")
