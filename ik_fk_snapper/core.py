"""Core IK/FK snap algorithms for Unreal Engine Control Rigs."""

from __future__ import annotations

import math
from dataclasses import dataclass
from typing import Callable, List, Optional

import unreal

from .config import LimbConfig

# ---------------------------------------------------------------------------
# Convenience aliases
# ---------------------------------------------------------------------------
_SeqLib = unreal.LevelSequenceEditorBlueprintLibrary
_CRSeqLib = unreal.ControlRigSequencerLibrary


# ---------------------------------------------------------------------------
# SnapContext — gathers everything needed from the current editor state
# ---------------------------------------------------------------------------

@dataclass
class SnapContext:
    """Resolved references to the level sequence, control rig, and hierarchy."""

    level_sequence: unreal.LevelSequence
    control_rig: unreal.ControlRig
    proxy: object  # ControlRigSequencerBindingProxy
    hierarchy: object  # URigHierarchy — no typed stub

    @staticmethod
    def from_editor(rig_index: int = 0) -> "SnapContext":
        """Build a SnapContext from the currently focused Sequencer.

        *rig_index* selects which control rig to use when the sequence
        contains more than one.  Use :func:`list_control_rigs` to
        discover available indices.

        Raises RuntimeError if a sequence or control rig cannot be found.
        """
        seq = _SeqLib.get_focused_level_sequence()
        if seq is None:
            raise RuntimeError(
                "No Level Sequence is open in Sequencer.  "
                "Please open a sequence that contains a Control Rig track."
            )

        rigs = _CRSeqLib.get_control_rigs(seq)
        if not rigs:
            raise RuntimeError(
                "No Control Rig found on any track in the active sequence."
            )

        if rig_index < 0 or rig_index >= len(rigs):
            raise RuntimeError(
                f"Rig index {rig_index} out of range (found {len(rigs)} rig(s))."
            )

        proxy = rigs[rig_index]
        rig = proxy.control_rig

        hierarchy = rig.get_hierarchy()
        return SnapContext(
            level_sequence=seq,
            control_rig=rig,
            proxy=proxy,
            hierarchy=hierarchy,
        )


def list_control_rigs() -> List[str]:
    """Return display names for all control rigs on the focused sequence.

    Returns an empty list if no sequence is open.
    """
    seq = _SeqLib.get_focused_level_sequence()
    if seq is None:
        return []
    rigs = _CRSeqLib.get_control_rigs(seq)
    return [p.control_rig.get_class().get_name() for p in rigs]


def list_controls(ctx: SnapContext) -> List[str]:
    """Return all control names from the rig."""
    keys = ctx.hierarchy.get_all_keys()
    return sorted([
        str(k.name) for k in keys
        if k.type == unreal.RigElementType.CONTROL
    ])


def list_bones(ctx: SnapContext) -> List[str]:
    """Return all bone names from the rig."""
    keys = ctx.hierarchy.get_all_keys()
    return sorted([
        str(k.name) for k in keys
        if k.type == unreal.RigElementType.BONE
    ])


def find_switch_control(ctx: SnapContext, ik_control: str) -> Optional[str]:
    """Find the IK/FK switch control that is a child of the given IK control.

    Returns None if no switch control is found.
    """
    ik_key = unreal.RigElementKey(name=ik_control, type=unreal.RigElementType.CONTROL)
    children = ctx.hierarchy.get_children(ik_key)

    for child in children:
        if child.type == unreal.RigElementType.CONTROL:
            name = str(child.name).lower()
            if "switch" in name or "ikfk" in name or "ik_fk" in name:
                return str(child.name)
    return None


def compute_ik_rotation_offset(ctx: SnapContext, ik_control: str, end_bone: str) -> List[float]:
    """Compute the quaternion delta between the end bone and IK control.

    Returns [x, y, z, w] such that ``bone_rot * delta = control_rot``.
    The rig should be posed so the IK matches the FK for accurate results.
    """
    bone_xf = _get_bone_world_transform(ctx.hierarchy, end_bone)
    ctrl_key = unreal.RigElementKey(name=ik_control, type=unreal.RigElementType.CONTROL)
    ctrl_xf = ctx.hierarchy.get_global_transform(ctrl_key)

    bq = bone_xf.rotation
    cq = ctrl_xf.rotation

    # delta = inverse(bone_rot) * control_rot
    inv_bx, inv_by, inv_bz, inv_bw = (-bq.x, -bq.y, -bq.z, bq.w)
    dx, dy, dz, dw = _quat_multiply(
        inv_bx, inv_by, inv_bz, inv_bw,
        cq.x, cq.y, cq.z, cq.w,
    )
    return [dx, dy, dz, dw]


# ---------------------------------------------------------------------------
# Low-level helpers
# ---------------------------------------------------------------------------

def _frame_number(frame: int) -> unreal.FrameNumber:
    """Wrap a plain int into an ``unreal.FrameNumber``."""
    return unreal.FrameNumber(value=frame)


def _move_playhead(frame: int) -> None:
    """Move the Sequencer playhead."""
    _SeqLib.set_current_time(float(frame))


def _get_bone_world_transform(
    hierarchy, bone_name: str
) -> unreal.Transform:
    """Read the *evaluated* world-space transform of a bone."""
    bone_key = unreal.RigElementKey(
        name=bone_name,
        type=unreal.RigElementType.BONE,
    )
    return hierarchy.get_global_transform(bone_key)


def _get_bone_local_transform(
    hierarchy, bone_name: str
) -> unreal.Transform:
    """Read the *evaluated* local-space transform of a bone."""
    bone_key = unreal.RigElementKey(
        name=bone_name,
        type=unreal.RigElementType.BONE,
    )
    return hierarchy.get_local_transform(bone_key)


def _get_control_offset(hierarchy, control_name: str) -> unreal.Transform:
    """Return the global control offset transform (cached per session)."""
    ctrl_key = unreal.RigElementKey(
        name=control_name,
        type=unreal.RigElementType.CONTROL,
    )
    return hierarchy.get_global_control_offset_transform(ctrl_key)


def _compute_ik_rotation_delta(hierarchy, limb: LimbConfig) -> list:
    """Compute the quaternion delta between the end bone and IK control.

    Returns [x, y, z, w] such that ``bone_rot * delta = control_rot``.
    Computed from the rig's initial (rest/bind) transforms so it works
    regardless of the current pose or IK/FK mode.
    """
    bone_key = unreal.RigElementKey(
        name=limb.bones[-1], type=unreal.RigElementType.BONE,
    )
    ctrl_key = unreal.RigElementKey(
        name=limb.ik_control, type=unreal.RigElementType.CONTROL,
    )

    bone_init = hierarchy.get_initial_global_transform(bone_key)
    ctrl_init = hierarchy.get_initial_global_transform(ctrl_key)

    bq = bone_init.rotation
    cq = ctrl_init.rotation

    # delta = inverse(bone_rot) * control_rot
    inv_bx, inv_by, inv_bz, inv_bw = (-bq.x, -bq.y, -bq.z, bq.w)
    dx, dy, dz, dw = _quat_multiply(
        inv_bx, inv_by, inv_bz, inv_bw,
        cq.x, cq.y, cq.z, cq.w,
    )
    return [dx, dy, dz, dw]


def _debug_ik_rotation(ctx: SnapContext, limb: LimbConfig) -> None:
    """Debug helper — run from the console to inspect rotation values.

    Usage::

        import importlib, ik_fk_snapper.core; importlib.reload(ik_fk_snapper.core)
        from ik_fk_snapper.core import SnapContext, _debug_ik_rotation
        from ik_fk_snapper.config import load_config, default_config_path
        ctx = SnapContext.from_editor(3)
        cfg = load_config(default_config_path())
        _debug_ik_rotation(ctx, cfg.limbs["arm_l"])
    """
    bone_name = limb.bones[-1]
    control_name = limb.ik_control

    bone_world = _get_bone_world_transform(ctx.hierarchy, bone_name)
    bq = bone_world.rotation

    offset = _get_control_offset(ctx.hierarchy, control_name)
    oq = offset.rotation

    # Also read the control's current global transform
    ctrl_key = unreal.RigElementKey(
        name=control_name, type=unreal.RigElementType.CONTROL,
    )
    ctrl_global = ctx.hierarchy.get_global_transform(ctrl_key)
    cq = ctrl_global.rotation

    # And the control's local (value) transform
    ctrl_local = ctx.hierarchy.get_local_transform(ctrl_key)
    lq = ctrl_local.rotation

    unreal.log(f"[DEBUG] Bone world rot:    x={bq.x:.6f} y={bq.y:.6f} z={bq.z:.6f} w={bq.w:.6f}")
    unreal.log(f"[DEBUG] Offset rot:        x={oq.x:.6f} y={oq.y:.6f} z={oq.z:.6f} w={oq.w:.6f}")
    unreal.log(f"[DEBUG] Offset pos:        x={offset.translation.x:.4f} y={offset.translation.y:.4f} z={offset.translation.z:.4f}")
    unreal.log(f"[DEBUG] Control global rot: x={cq.x:.6f} y={cq.y:.6f} z={cq.z:.6f} w={cq.w:.6f}")
    unreal.log(f"[DEBUG] Control local rot:  x={lq.x:.6f} y={lq.y:.6f} z={lq.z:.6f} w={lq.w:.6f}")
    unreal.log(f"[DEBUG] Control global pos: x={ctrl_global.translation.x:.4f} y={ctrl_global.translation.y:.4f} z={ctrl_global.translation.z:.4f}")

    # Try different rotation formulas: which one produces ctrl_global.rot from bone_world.rot?
    # A: inverse(offset_rot) * bone_rot
    inv_ox, inv_oy, inv_oz, inv_ow = (-oq.x, -oq.y, -oq.z, oq.w)
    ax, ay, az, aw = _quat_multiply(inv_ox, inv_oy, inv_oz, inv_ow, bq.x, bq.y, bq.z, bq.w)
    unreal.log(f"[DEBUG] inv(offset)*bone:  x={ax:.6f} y={ay:.6f} z={az:.6f} w={aw:.6f}")

    # B: bone_rot * inverse(offset_rot)
    bx2, by2, bz2, bw2 = _quat_multiply(bq.x, bq.y, bq.z, bq.w, inv_ox, inv_oy, inv_oz, inv_ow)
    unreal.log(f"[DEBUG] bone*inv(offset):  x={bx2:.6f} y={by2:.6f} z={bz2:.6f} w={bw2:.6f}")

    # C: offset_rot * bone_rot
    cx, cy, cz2, cw = _quat_multiply(oq.x, oq.y, oq.z, oq.w, bq.x, bq.y, bq.z, bq.w)
    unreal.log(f"[DEBUG] offset*bone:       x={cx:.6f} y={cy:.6f} z={cz2:.6f} w={cw:.6f}")

    # D: bone_rot * offset_rot
    dx, dy, dz, dw = _quat_multiply(bq.x, bq.y, bq.z, bq.w, oq.x, oq.y, oq.z, oq.w)
    unreal.log(f"[DEBUG] bone*offset:       x={dx:.6f} y={dy:.6f} z={dz:.6f} w={dw:.6f}")

    # Try initial/rest transforms
    try:
        bone_key = unreal.RigElementKey(name=bone_name, type=unreal.RigElementType.BONE)
        ctrl_key2 = unreal.RigElementKey(name=control_name, type=unreal.RigElementType.CONTROL)
        bone_init = ctx.hierarchy.get_initial_global_transform(bone_key)
        ctrl_init = ctx.hierarchy.get_initial_global_transform(ctrl_key2)
        biq = bone_init.rotation
        ciq = ctrl_init.rotation
        unreal.log(f"[DEBUG] Bone INITIAL rot:  x={biq.x:.6f} y={biq.y:.6f} z={biq.z:.6f} w={biq.w:.6f}")
        unreal.log(f"[DEBUG] Ctrl INITIAL rot:  x={ciq.x:.6f} y={ciq.y:.6f} z={ciq.z:.6f} w={ciq.w:.6f}")

        # Compute delta from initial transforms
        delta = _compute_ik_rotation_delta(ctx.hierarchy, limb)
        unreal.log(f"[DEBUG] Computed delta:     x={delta[0]:.6f} y={delta[1]:.6f} z={delta[2]:.6f} w={delta[3]:.6f}")
        unreal.log(f"[DEBUG] Hardcoded delta was: x=-0.715010 y=-0.005781 z=0.012597 w=-0.698977")
    except Exception as exc:
        unreal.log(f"[DEBUG] get_initial_global_transform failed: {exc}")

    pass


def _debug_fk_controls(ctx: SnapContext, limb: LimbConfig) -> None:
    """Debug FK controls — run from console to inspect rotation values.

    Usage::

        import importlib, ik_fk_snapper.core; importlib.reload(ik_fk_snapper.core)
        from ik_fk_snapper.core import SnapContext, _debug_fk_controls
        from ik_fk_snapper.config import load_config, default_config_path
        ctx = SnapContext.from_editor(3)
        cfg = load_config(default_config_path())
        _debug_fk_controls(ctx, cfg.limbs["arm_l"])
    """
    for bone_name, fk_ctrl in zip(limb.bones, limb.fk_controls):
        bone_world = _get_bone_world_transform(ctx.hierarchy, bone_name)
        bq = bone_world.rotation

        ctrl_key = unreal.RigElementKey(name=fk_ctrl, type=unreal.RigElementType.CONTROL)
        ctrl_global = ctx.hierarchy.get_global_transform(ctrl_key)
        cq = ctrl_global.rotation

        offset = _get_control_offset(ctx.hierarchy, fk_ctrl)
        oq = offset.rotation

        euler_order = _get_preferred_euler_order(ctx.hierarchy, fk_ctrl)

        # Compute delta: inverse(bone) * control
        inv_bx, inv_by, inv_bz, inv_bw = (-bq.x, -bq.y, -bq.z, bq.w)
        dx, dy, dz, dw = _quat_multiply(inv_bx, inv_by, inv_bz, inv_bw, cq.x, cq.y, cq.z, cq.w)

        unreal.log(f"[DEBUG] --- {fk_ctrl} ---")
        unreal.log(f"[DEBUG]   Bone world rot: x={bq.x:.6f} y={bq.y:.6f} z={bq.z:.6f} w={bq.w:.6f}")
        unreal.log(f"[DEBUG]   Ctrl global rot: x={cq.x:.6f} y={cq.y:.6f} z={cq.z:.6f} w={cq.w:.6f}")
        unreal.log(f"[DEBUG]   Offset rot: x={oq.x:.6f} y={oq.y:.6f} z={oq.z:.6f} w={oq.w:.6f}")
        unreal.log(f"[DEBUG]   Offset pos: x={offset.translation.x:.4f} y={offset.translation.y:.4f} z={offset.translation.z:.4f}")
        unreal.log(f"[DEBUG]   Euler order: {euler_order}")
        unreal.log(f"[DEBUG]   Delta inv(bone)*ctrl: x={dx:.6f} y={dy:.6f} z={dz:.6f} w={dw:.6f}")


def _probe_switch_type(
    ctx: SnapContext, control_name: str, value: float, frame: int
) -> None:
    """Try every setter on the switch control and log which ones succeed.

    Run once from the Unreal Python console to discover the correct type::

        from ik_fk_snapper.core import SnapContext, _probe_switch_type
        ctx = SnapContext.from_editor(3)
        _probe_switch_type(ctx, "IK FK Switch", 1.0, 0)
    """
    fn = _frame_number(frame)
    tu = unreal.MovieSceneTimeUnit.DISPLAY_RATE
    seq = ctx.level_sequence
    rig = ctx.control_rig

    setters = [
        ("bool",   lambda: _CRSeqLib.set_local_control_rig_bool(seq, rig, control_name, fn, value >= 0.5, tu, True)),
        ("int",    lambda: _CRSeqLib.set_local_control_rig_int(seq, rig, control_name, fn, int(value), tu, True)),
        ("float",  lambda: _CRSeqLib.set_local_control_rig_float(seq, rig, control_name, fn, value, tu, True)),
        ("int2",   lambda: _CRSeqLib.set_local_control_rig_int(seq, rig, control_name, fn, 1, tu, True)),
        ("bool_t", lambda: _CRSeqLib.set_local_control_rig_bool(seq, rig, control_name, fn, True, tu, True)),
    ]

    for name, setter in setters:
        unreal.log(f"[IKFKSnapper] Trying {name}...")
        try:
            setter()
        except Exception as exc:
            unreal.log(f"[IKFKSnapper]   {name}: EXCEPTION: {exc}")
        else:
            unreal.log(f"[IKFKSnapper]   {name}: call returned (check for Wrong Type above)")


def _set_switch_value(
    ctx: SnapContext, limb: LimbConfig, value: float, frame: int
) -> None:
    """Key the IK/FK switch control at *frame*."""
    fn = _frame_number(frame)
    switch_type = limb.switch_type

    unreal.log(
        f"[IKFKSnapper] _set_switch_value: control='{limb.ikfk_switch_control}', "
        f"type='{switch_type}', value={value}, frame={frame}"
    )

    if switch_type == "bool":
        _CRSeqLib.set_local_control_rig_bool(
            ctx.level_sequence, ctx.control_rig,
            limb.ikfk_switch_control, fn,
            bool(value >= 0.5),
            unreal.MovieSceneTimeUnit.DISPLAY_RATE, True,
        )
    elif switch_type == "int":
        _CRSeqLib.set_local_control_rig_int(
            ctx.level_sequence, ctx.control_rig,
            limb.ikfk_switch_control, fn,
            int(value),
            unreal.MovieSceneTimeUnit.DISPLAY_RATE, True,
        )
    else:
        _CRSeqLib.set_local_control_rig_float(
            ctx.level_sequence, ctx.control_rig,
            limb.ikfk_switch_control, fn,
            value,
            unreal.MovieSceneTimeUnit.DISPLAY_RATE, True,
        )


def _world_to_local(
    hierarchy, control_name: str, world_xform: unreal.Transform
) -> unreal.Transform:
    """Convert a world-space transform to a control's local space.

    The control's world transform is ``global_offset * local_value``.
    Therefore ``local_value = inverse(global_offset) * world``:

        local_rot = conjugate(offset_rot) * world_rot
        local_pos = rotate(conjugate(offset_rot), world_pos - offset_pos)
    """
    offset = _get_control_offset(hierarchy, control_name)
    oq = offset.rotation

    # Inverse of the offset rotation (conjugate for unit quaternions)
    inv_ox, inv_oy, inv_oz, inv_ow = (-oq.x, -oq.y, -oq.z, oq.w)

    # Translate then rotate the position into local space
    dx = world_xform.translation.x - offset.translation.x
    dy = world_xform.translation.y - offset.translation.y
    dz = world_xform.translation.z - offset.translation.z
    lx, ly, lz = _quat_rotate_vector(inv_ox, inv_oy, inv_oz, inv_ow, dx, dy, dz)

    # Rotate into local space
    wq = world_xform.rotation
    rx, ry, rz, rw = _quat_multiply(
        inv_ox, inv_oy, inv_oz, inv_ow,
        wq.x, wq.y, wq.z, wq.w,
    )
    local_rot = unreal.Quat(x=rx, y=ry, z=rz, w=rw)

    return unreal.Transform(
        location=unreal.Vector(x=lx, y=ly, z=lz),
        rotation=local_rot.rotator(),
        scale=unreal.Vector(x=1, y=1, z=1),
    )


def _set_control_transform(
    ctx: SnapContext,
    control_name: str,
    xform: unreal.Transform,
    frame: int,
    control_type: str = "world_transform",
) -> None:
    """Key a control's transform at *frame* using the specified type.

    When *control_type* is ``world_transform``, *xform* is treated as a
    world-space transform and converted to the control's local space
    (subtracting the control offset) before keying.
    """
    fn = _frame_number(frame)
    ct = control_type.lower()
    euler_order = _get_preferred_euler_order(ctx.hierarchy, control_name)

    if ct == "world_transform":
        offset = _get_control_offset(ctx.hierarchy, control_name)
        unreal.log(f"[IKFKSnapper] _set_control_transform: control='{control_name}' offset_pos=({offset.translation.x:.2f}, {offset.translation.y:.2f}, {offset.translation.z:.2f})")
        unreal.log(f"[IKFKSnapper]   world_pos=({xform.translation.x:.2f}, {xform.translation.y:.2f}, {xform.translation.z:.2f})")
        local = _world_to_local(ctx.hierarchy, control_name, xform)
        euler = _transform_to_euler(local, euler_order)
        unreal.log(f"[IKFKSnapper]   local_pos=({euler.location.x:.2f}, {euler.location.y:.2f}, {euler.location.z:.2f})")
        _CRSeqLib.set_local_control_rig_euler_transform(
            ctx.level_sequence, ctx.control_rig,
            control_name, fn, euler,
            unreal.MovieSceneTimeUnit.DISPLAY_RATE, True,
        )
    elif ct == "euler_transform":
        euler = _transform_to_euler(xform, euler_order)
        _CRSeqLib.set_local_control_rig_euler_transform(
            ctx.level_sequence, ctx.control_rig,
            control_name, fn, euler,
            unreal.MovieSceneTimeUnit.DISPLAY_RATE, True,
        )
    elif ct in ("position", "vector"):
        local = _world_to_local(ctx.hierarchy, control_name, xform)
        _CRSeqLib.set_local_control_rig_position(
            ctx.level_sequence, ctx.control_rig,
            control_name, fn, local.translation,
            unreal.MovieSceneTimeUnit.DISPLAY_RATE, True,
        )
    elif ct == "transform":
        _CRSeqLib.set_local_control_rig_transform(
            ctx.level_sequence, ctx.control_rig,
            control_name, fn, xform,
            unreal.MovieSceneTimeUnit.DISPLAY_RATE, True,
        )
    elif ct == "transform_no_scale":
        _CRSeqLib.set_local_control_rig_transform_no_scale(
            ctx.level_sequence, ctx.control_rig,
            control_name, fn, xform,
            unreal.MovieSceneTimeUnit.DISPLAY_RATE, True,
        )
    elif ct == "rotator":
        _CRSeqLib.set_local_control_rig_rotator(
            ctx.level_sequence, ctx.control_rig,
            control_name, fn, xform.rotation.rotator(),
            unreal.MovieSceneTimeUnit.DISPLAY_RATE, True,
        )
    else:
        local = _world_to_local(ctx.hierarchy, control_name, xform)
        euler = _transform_to_euler(local, euler_order)
        _CRSeqLib.set_local_control_rig_euler_transform(
            ctx.level_sequence, ctx.control_rig,
            control_name, fn, euler,
            unreal.MovieSceneTimeUnit.DISPLAY_RATE, True,
        )


# ---------------------------------------------------------------------------
# Math helpers
# ---------------------------------------------------------------------------

def _vec(t: unreal.Transform) -> unreal.Vector:
    return t.translation


def _quat_to_euler_yzx(qx, qy, qz, qw):
    """Decompose a quaternion into (pitch, yaw, roll) using YZX rotation order.

    Returns degrees.  Matches Unreal's ``EulerRotationOrder.YZX`` convention.
    """
    # Rotation matrix elements from quaternion
    xx, yy, zz = qx * qx, qy * qy, qz * qz
    xy, xz, yz = qx * qy, qx * qz, qy * qz
    xw, yw, zw = qx * qw, qy * qw, qz * qw

    r00 = 1.0 - 2.0 * (yy + zz)
    r01 = 2.0 * (xy - zw)
    r02 = 2.0 * (xz + yw)
    r11 = 1.0 - 2.0 * (xx + zz)
    r21 = 2.0 * (yz + xw)

    # XZY intrinsic (= YZX extrinsic) decomposition
    sin_yaw = max(-1.0, min(1.0, -r01))
    yaw = math.degrees(math.asin(sin_yaw))
    pitch = math.degrees(-math.atan2(r02, r00))
    roll = math.degrees(-math.atan2(r21, r11))
    return pitch, yaw, roll


def _get_preferred_euler_order(hierarchy, control_name: str) -> str:
    """Return the preferred euler rotation order string for a control."""
    ctrl_key = unreal.RigElementKey(
        name=control_name, type=unreal.RigElementType.CONTROL,
    )
    try:
        order = hierarchy.get_control_preferred_euler_rotation_order(ctrl_key)
        return str(order)
    except Exception:
        return ""


def _transform_to_euler(xform: unreal.Transform, euler_order: str = "") -> unreal.EulerTransform:
    """Convert a plain Transform into an EulerTransform.

    When *euler_order* contains ``YZX``, the quaternion is decomposed using
    the YZX rotation order to match the control's preferred convention.
    """
    if "YZX" in euler_order.upper():
        q = xform.rotation
        pitch, yaw, roll = _quat_to_euler_yzx(q.x, q.y, q.z, q.w)
        return unreal.EulerTransform(
            location=xform.translation,
            rotation=unreal.Rotator(pitch=pitch, yaw=yaw, roll=roll),
            scale=xform.scale3d,
        )

    rot = xform.rotation.rotator()
    return unreal.EulerTransform(
        location=xform.translation,
        rotation=unreal.Rotator(
            pitch=rot.pitch,
            yaw=rot.yaw,
            roll=rot.roll,
        ),
        scale=xform.scale3d,
    )


def _quat_multiply(a_x, a_y, a_z, a_w, b_x, b_y, b_z, b_w):
    """Hamilton product of two quaternions."""
    return (
        a_w*b_x + a_x*b_w + a_y*b_z - a_z*b_y,
        a_w*b_y - a_x*b_z + a_y*b_w + a_z*b_x,
        a_w*b_z + a_x*b_y - a_y*b_x + a_z*b_w,
        a_w*b_w - a_x*b_x - a_y*b_y - a_z*b_z,
    )


def _quat_rotate_vector(qx, qy, qz, qw, vx, vy, vz):
    """Rotate a vector by a quaternion: v' = q * v * conjugate(q)."""
    # q * (vx, vy, vz, 0)
    tx, ty, tz, tw = _quat_multiply(qx, qy, qz, qw, vx, vy, vz, 0.0)
    # result * conjugate(q)
    rx, ry, rz, _ = _quat_multiply(tx, ty, tz, tw, -qx, -qy, -qz, qw)
    return (rx, ry, rz)


def _apply_rotation_offset(
    xform: unreal.Transform, offset: list
) -> unreal.Transform:
    """Return a copy of *xform* with a quaternion offset applied in local space.

    *offset* is [x, y, z, w].  The result rotation is ``xform.rot * offset``.
    """
    if not offset or len(offset) < 4:
        return xform
    ox, oy, oz, ow = offset
    # Identity check
    if abs(ox) < 1e-6 and abs(oy) < 1e-6 and abs(oz) < 1e-6 and abs(ow - 1.0) < 1e-6:
        return xform

    q = xform.rotation
    rx, ry, rz, rw = _quat_multiply(q.x, q.y, q.z, q.w, ox, oy, oz, ow)
    new_rot = unreal.Quat(x=rx, y=ry, z=rz, w=rw)

    return unreal.Transform(
        location=xform.translation,
        rotation=new_rot.rotator(),
        scale=xform.scale3d,
    )


def _compute_pole_target(
    root_pos: unreal.Vector,
    mid_pos: unreal.Vector,
    end_pos: unreal.Vector,
    offset: float,
) -> unreal.Vector:
    """Compute a pole-vector target position from a three-joint chain.

    The result lies along the direction from the root-end midpoint toward the
    mid joint, extended by *offset* units.
    """
    midpoint = unreal.Vector(
        (root_pos.x + end_pos.x) * 0.5,
        (root_pos.y + end_pos.y) * 0.5,
        (root_pos.z + end_pos.z) * 0.5,
    )
    dx = mid_pos.x - midpoint.x
    dy = mid_pos.y - midpoint.y
    dz = mid_pos.z - midpoint.z
    length = math.sqrt(dx * dx + dy * dy + dz * dz)
    if length < 1e-6:
        return unreal.Vector(mid_pos.x, mid_pos.y + offset, mid_pos.z)

    scale = offset / length
    return unreal.Vector(
        mid_pos.x + dx * scale,
        mid_pos.y + dy * scale,
        mid_pos.z + dz * scale,
    )


# ---------------------------------------------------------------------------
# Single-frame snap (reads current rig evaluation — call after playhead
# has settled on the desired frame via a tick callback)
# ---------------------------------------------------------------------------

def snap_fk_to_ik_at_frame(
    ctx: SnapContext, limb: LimbConfig, frame: int,
    key_switch: bool = True,
) -> None:
    """Match the IK controls to the current FK pose at *frame*.

    IMPORTANT: The hierarchy must already be evaluated at *frame*.  The
    caller is responsible for moving the playhead and waiting for an
    engine tick before calling this function.

    When *key_switch* is False the IK/FK switch control is left untouched.
    This is used by range operations which defer switch keying until all
    frames have been processed (otherwise keying the switch on frame N
    causes the rig to evaluate in the wrong mode on frame N+1).
    """
    # Read bone world transforms (rig already evaluated at this frame)
    unreal.log(f"[IKFKSnapper] snap_fk_to_ik: limb={limb.label}, ik_control={limb.ik_control}, pole={limb.pole_control}")
    unreal.log(f"[IKFKSnapper]   bones: {limb.bones}")
    root_xform = _get_bone_world_transform(ctx.hierarchy, limb.bones[0])
    mid_xform = _get_bone_world_transform(ctx.hierarchy, limb.bones[1])
    end_xform = _get_bone_world_transform(ctx.hierarchy, limb.bones[-1])

    # IK control ← end bone (with rotation offset applied)
    ik_xform = _apply_rotation_offset(end_xform, limb.ik_rotation_offset)
    _set_control_transform(ctx, limb.ik_control, ik_xform, frame, limb.ik_control_type)

    # Pole target
    pole_pos = _compute_pole_target(
        _vec(root_xform), _vec(mid_xform), _vec(end_xform), limb.pole_offset
    )
    pole_xform = unreal.Transform(
        location=pole_pos,
        rotation=unreal.Rotator(),
        scale=unreal.Vector(x=1, y=1, z=1),
    )
    _set_control_transform(ctx, limb.pole_control, pole_xform, frame, limb.pole_control_type)

    # Switch to IK
    if key_switch:
        _set_switch_value(ctx, limb, limb.ik_value, frame)


def snap_ik_to_fk_at_frame(
    ctx: SnapContext, limb: LimbConfig, frame: int,
    key_switch: bool = True,
) -> None:
    """Match the FK controls to the current IK pose at *frame*.

    IMPORTANT: The hierarchy must already be evaluated at *frame*.

    When *key_switch* is False the IK/FK switch control is left untouched.
    """
    # Set FK controls to match bone world rotations.
    # For child controls, the offset rotation equals the parent bone's world
    # rotation, so we compute: local_rot = inverse(parent_bone_world) * bone_world
    # For the first control, we use its actual offset.
    fn = _frame_number(frame)
    bone_world_rots = []  # Cache bone world rotations

    for bone_name in limb.bones:
        bone_world = _get_bone_world_transform(ctx.hierarchy, bone_name)
        bone_world_rots.append(bone_world.rotation)

    for i, (bone_name, fk_ctrl) in enumerate(zip(limb.bones, limb.fk_controls)):
        bq = bone_world_rots[i]

        if i == 0:
            # First control: use its actual offset
            offset = _get_control_offset(ctx.hierarchy, fk_ctrl)
            oq = offset.rotation
        else:
            # Child controls: offset rotation = parent bone's world rotation
            oq = bone_world_rots[i - 1]

        # local_rot = inverse(offset_rot) * bone_world_rot
        inv_ox, inv_oy, inv_oz, inv_ow = (-oq.x, -oq.y, -oq.z, oq.w)
        rx, ry, rz, rw = _quat_multiply(
            inv_ox, inv_oy, inv_oz, inv_ow,
            bq.x, bq.y, bq.z, bq.w,
        )

        # Decompose using the control's preferred euler order
        euler_order = _get_preferred_euler_order(ctx.hierarchy, fk_ctrl)
        if "YZX" in euler_order.upper():
            pitch, yaw, roll = _quat_to_euler_yzx(rx, ry, rz, rw)
        else:
            rot = unreal.Quat(x=rx, y=ry, z=rz, w=rw).rotator()
            pitch, yaw, roll = rot.pitch, rot.yaw, rot.roll

        euler = unreal.EulerTransform(
            location=unreal.Vector(0, 0, 0),
            rotation=unreal.Rotator(pitch=pitch, yaw=yaw, roll=roll),
            scale=unreal.Vector(x=1, y=1, z=1),
        )
        _CRSeqLib.set_local_control_rig_euler_transform(
            ctx.level_sequence, ctx.control_rig,
            fk_ctrl, fn, euler,
            unreal.MovieSceneTimeUnit.DISPLAY_RATE, True,
        )

    # Switch to FK
    if key_switch:
        _set_switch_value(ctx, limb, limb.fk_value, frame)


# ---------------------------------------------------------------------------
# Tick-based range processing
# ---------------------------------------------------------------------------

class _RangeSnapJob:
    """Processes one frame per engine tick so the rig evaluates between frames."""

    def __init__(
        self,
        ctx: SnapContext,
        limb: LimbConfig,
        frames: List[int],
        direction: str,
        progress_cb: Optional[Callable[[int, int], None]] = None,
        done_cb: Optional[Callable[[], None]] = None,
    ) -> None:
        self.ctx = ctx
        self.limb = limb
        self.frames = frames
        self.direction = direction
        self.progress_cb = progress_cb
        self.done_cb = done_cb
        self.total = len(frames)
        self.index = 0
        self.original_time = _SeqLib.get_current_time()
        self._tick_handle = None
        self._pending_snap = False

    def start(self) -> None:
        """Begin processing.  Moves playhead to the first frame."""
        if not self.frames:
            if self.done_cb:
                self.done_cb()
            return
        # Move playhead to first frame; snap will happen on next tick
        # after the rig has evaluated.
        _move_playhead(self.frames[0])
        self._pending_snap = True
        self._tick_handle = unreal.register_slate_post_tick_callback(self._on_tick)

    def _on_tick(self, delta_time: float) -> None:
        """Called each engine tick.  Alternates between snapping and advancing."""
        if self.index >= self.total:
            self._finish()
            return

        if self._pending_snap:
            # Rig has evaluated at the current frame — do the snap
            # key_switch=False: defer switch keying so the rig stays in the
            # original mode for correct bone evaluation on subsequent frames.
            frame = self.frames[self.index]
            if self.direction == "fk_to_ik":
                snap_fk_to_ik_at_frame(self.ctx, self.limb, frame, key_switch=False)
            else:
                snap_ik_to_fk_at_frame(self.ctx, self.limb, frame, key_switch=False)

            self.index += 1
            if self.progress_cb:
                self.progress_cb(self.index, self.total)

            if self.index < self.total:
                # Advance playhead to next frame; wait for next tick
                _move_playhead(self.frames[self.index])
                self._pending_snap = True
            else:
                self._finish()
        # _pending_snap stays True — we snap on every tick after playhead move

    def _finish(self) -> None:
        if self._tick_handle is not None:
            unreal.unregister_slate_post_tick_callback(self._tick_handle)
            self._tick_handle = None

        # Key the IK/FK switch for every frame in the range.
        # This is deferred from per-frame processing so the rig stays in
        # the source mode throughout the range (correct bone evaluation).
        switch_value = (
            self.limb.ik_value if self.direction == "fk_to_ik"
            else self.limb.fk_value
        )
        for frame in self.frames:
            _set_switch_value(self.ctx, self.limb, switch_value, frame)

        # Key the switch back to the original value one frame after the range
        # so animation beyond the snapped region isn't affected.
        restore_value = (
            self.limb.fk_value if self.direction == "fk_to_ik"
            else self.limb.ik_value
        )
        last_frame = self.frames[-1]
        _set_switch_value(self.ctx, self.limb, restore_value, last_frame + 1)

        _SeqLib.set_current_time(self.original_time)
        unreal.log(f"[IKFKSnapper] Range snap complete: {self.total} frames")
        if self.done_cb:
            self.done_cb()


def snap_fk_to_ik_range(
    ctx: SnapContext,
    limb: LimbConfig,
    start_frame: int,
    end_frame: int,
    progress_cb: Optional[Callable[[int, int], None]] = None,
    done_cb: Optional[Callable[[], None]] = None,
) -> None:
    """Snap FK→IK for every frame in [start_frame, end_frame].

    Uses a tick-based approach: one frame processed per engine tick so the
    rig re-evaluates between frames.  This is asynchronous — *done_cb* is
    called when finished.
    """
    frames = list(range(start_frame, end_frame + 1))
    job = _RangeSnapJob(ctx, limb, frames, "fk_to_ik", progress_cb, done_cb)
    job.start()


def snap_ik_to_fk_range(
    ctx: SnapContext,
    limb: LimbConfig,
    start_frame: int,
    end_frame: int,
    progress_cb: Optional[Callable[[int, int], None]] = None,
    done_cb: Optional[Callable[[], None]] = None,
) -> None:
    """Snap IK→FK for every frame in [start_frame, end_frame].

    Uses a tick-based approach: one frame processed per engine tick so the
    rig re-evaluates between frames.  This is asynchronous — *done_cb* is
    called when finished.
    """
    frames = list(range(start_frame, end_frame + 1))
    job = _RangeSnapJob(ctx, limb, frames, "ik_to_fk", progress_cb, done_cb)
    job.start()
