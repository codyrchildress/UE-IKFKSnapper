# IK/FK Snapper for Unreal Engine

A Python tool for snapping IK controls to FK poses (and vice versa) in Unreal Engine 5's Control Rig within Sequencer.

## Features

- **FK → IK Snapping**: Match IK controls to the current FK pose
- **IK → FK Snapping**: Match FK controls to the current IK pose
- **Frame Range Support**: Snap across a range of frames with progress feedback
- **Configurable Limbs**: JSON configuration for any rig's control/bone naming conventions
- **Automatic Switch Keying**: Keys the IK/FK switch control and restores it after the range
- **Undo Support**: All operations can be undone with Ctrl+Z

## Installation

1. Copy the `IKFKSnapper` folder to your Unreal project's Python path, or add it to **Project Settings → Plugins → Python → Additional Paths**

2. The tool will auto-register in the **Tools** menu when the editor starts (via `init_unreal.py`)

3. Alternatively, run manually from the Python console:
   ```python
   import ik_fk_snapper
   ik_fk_snapper.launch()
   ```

## Configuration

Edit `limb_config.json` to match your rig's control and bone names:

```json
{
    "limbs": {
        "arm_l": {
            "label": "Left Arm",
            "fk_controls": ["upperarm_fk_ctrl_l", "lowerarm_fk_ctrl_l", "hand_fk_ctrl_l"],
            "ik_control": "hand_ik_ctrl_l",
            "pole_control": "elbow_pv_ctrl_l",
            "ikfk_switch_control": "arm_ikfk_switch_l",
            "bones": ["upperarm_l", "lowerarm_l", "hand_l"],
            "ik_value": 0,
            "fk_value": 1,
            "pole_offset": 50.0,
            "switch_type": "bool",
            "fk_control_type": "world_transform",
            "ik_control_type": "world_transform",
            "pole_control_type": "vector",
            "ik_rotation_offset": [0.0, 0.0, 0.0, 1.0]
        }
    }
}
```

### Configuration Fields

| Field | Description |
|-------|-------------|
| `label` | Display name in the UI |
| `fk_controls` | List of FK control names (shoulder, elbow, wrist) |
| `ik_control` | IK hand/foot control name |
| `pole_control` | Pole vector control name |
| `ikfk_switch_control` | IK/FK blend control name |
| `bones` | Corresponding bone names in the skeleton |
| `ik_value` | Switch value for IK mode (depends on your rig) |
| `fk_value` | Switch value for FK mode |
| `pole_offset` | Distance for computed pole vector position |
| `switch_type` | Type of switch control: `"bool"`, `"int"`, or `"float"` |
| `fk_control_type` | Usually `"world_transform"` |
| `ik_control_type` | Usually `"world_transform"` |
| `pole_control_type` | Usually `"vector"` or `"position"` |
| `ik_rotation_offset` | Quaternion [x,y,z,w] delta between bone and IK control rotation |

### Setup Wizard (Recommended)

The easiest way to configure a new limb is using the built-in Setup Wizard:

1. Open the IK/FK Snapper tool
2. Select your Control Rig from the dropdown
3. Click **"+ Setup New Limb"**
4. Fill in the fields using the dropdown lists (populated from your rig):
   - **Limb Key**: Unique identifier (e.g., `arm_l`, `leg_r`)
   - **Label**: Display name in the UI
   - **FK Controls**: Select the 3 FK controls (root, mid, end)
   - **Bones**: Select the corresponding 3 bones
   - **IK Control**: The IK hand/foot control
   - **Pole Control**: The pole vector control
   - **IK/FK Switch**: Auto-detected when you select the IK control
5. Set the switch values (IK=0, FK=1 or vice versa depending on your rig)
6. **Pose the limb** so IK matches FK exactly, then click **"Compute"** to calculate the rotation offset
7. Click **"Save Limb"**

### Manual Configuration

Alternatively, edit `limb_config.json` directly.

### Finding the IK Rotation Offset Manually

If you need to compute the rotation offset manually:

1. Manually pose the arm in FK mode
2. Manually match the IK control to the hand bone
3. Run this in the Python console to compute the delta:

```python
import unreal
from ik_fk_snapper.core import SnapContext, _get_bone_world_transform, _quat_multiply

ctx = SnapContext.from_editor(0)  # Adjust rig index as needed
bone_xf = _get_bone_world_transform(ctx.hierarchy, "hand_l")  # Your bone name
ctrl_key = unreal.RigElementKey(name="hand_ik_ctrl_l", type=unreal.RigElementType.CONTROL)
ctrl_xf = ctx.hierarchy.get_global_transform(ctrl_key)

bq = bone_xf.rotation
cq = ctrl_xf.rotation
# delta = inverse(bone) * control
inv_bx, inv_by, inv_bz, inv_bw = (-bq.x, -bq.y, -bq.z, bq.w)
dx, dy, dz, dw = _quat_multiply(inv_bx, inv_by, inv_bz, inv_bw, cq.x, cq.y, cq.z, cq.w)
print(f"ik_rotation_offset: [{dx:.6f}, {dy:.6f}, {dz:.6f}, {dw:.6f}]")
```

## Usage

1. Open a Level Sequence containing a skeletal mesh with a Control Rig track
2. Launch the tool from **Tools → IK/FK Snapper**
3. Select the correct Control Rig from the dropdown
4. Load/browse to your `limb_config.json`
5. For single-frame snap: position the playhead and click **FK→IK** or **IK→FK**
6. For range snap: check **Use Range**, set start/end frames (or click **From Sequencer**), then click the snap button

## Requirements

- Unreal Engine 5.x with Python scripting enabled
- A skeletal mesh with a Control Rig containing IK/FK controls

## File Structure

```
IKFKSnapper/
├── init_unreal.py          # Auto-registers Tools menu entry
├── limb_config.json        # User-editable control/bone mappings
└── ik_fk_snapper/
    ├── __init__.py         # Package init + launch()
    ├── config.py           # Configuration loading and validation
    ├── core.py             # Snap algorithms
    └── ui.py               # Tkinter UI
```

## License

MIT License
