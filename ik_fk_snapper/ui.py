"""Tkinter-based UI for the IK/FK Snapper, running inside Unreal Editor."""

from __future__ import annotations

import os
import tkinter as tk
from tkinter import filedialog, ttk
import traceback
from typing import Optional

import unreal

from .config import LimbConfig, SnapperConfig, default_config_path, load_config, save_config
from .core import (
    SnapContext,
    list_control_rigs,
    list_controls,
    list_bones,
    find_switch_control,
    compute_ik_rotation_offset,
    snap_fk_to_ik_at_frame,
    snap_fk_to_ik_range,
    snap_ik_to_fk_at_frame,
    snap_ik_to_fk_range,
)

# ---------------------------------------------------------------------------
# Singleton guard
# ---------------------------------------------------------------------------
_window_instance: Optional["IKFKSnapperWindow"] = None
_tick_handle = None


# ---------------------------------------------------------------------------
# Tkinter ↔ Unreal tick bridge
# ---------------------------------------------------------------------------

def _tk_tick(delta_time: float) -> None:
    """Pump the Tkinter event loop once per Slate tick."""
    global _window_instance
    if _window_instance is not None and _window_instance._root is not None:
        try:
            _window_instance._root.update()
        except tk.TclError:
            # Window was destroyed externally
            _window_instance = None


def _register_tick() -> None:
    global _tick_handle
    if _tick_handle is None:
        _tick_handle = unreal.register_slate_post_tick_callback(_tk_tick)


# ---------------------------------------------------------------------------
# Limb Setup Wizard
# ---------------------------------------------------------------------------

class LimbSetupWizard:
    """Dialog for setting up a new limb configuration."""

    def __init__(self, parent: tk.Toplevel, ctx: SnapContext, config: SnapperConfig, on_save: callable) -> None:
        self._ctx = ctx
        self._config = config
        self._on_save = on_save

        self._dialog = tk.Toplevel(parent)
        self._dialog.title("Setup New Limb")
        self._dialog.minsize(500, 400)
        self._dialog.attributes("-topmost", True)
        self._dialog.transient(parent)
        self._dialog.grab_set()

        self._controls = list_controls(ctx)
        self._bones = list_bones(ctx)

        self._build_ui()

    def _build_ui(self) -> None:
        pad = {"padx": 5, "pady": 3}
        dialog = self._dialog

        # --- Basic Info ---
        info_frame = ttk.LabelFrame(dialog, text="Basic Info")
        info_frame.pack(fill="x", **pad)

        row = ttk.Frame(info_frame)
        row.pack(fill="x", **pad)
        ttk.Label(row, text="Limb Key:", width=15).pack(side="left")
        self._key_var = tk.StringVar(value="arm_l")
        ttk.Entry(row, textvariable=self._key_var, width=20).pack(side="left", fill="x", expand=True)

        row = ttk.Frame(info_frame)
        row.pack(fill="x", **pad)
        ttk.Label(row, text="Label:", width=15).pack(side="left")
        self._label_var = tk.StringVar(value="Left Arm")
        ttk.Entry(row, textvariable=self._label_var, width=20).pack(side="left", fill="x", expand=True)

        # --- FK Controls ---
        fk_frame = ttk.LabelFrame(dialog, text="FK Controls (select 3: shoulder/hip, elbow/knee, wrist/ankle)")
        fk_frame.pack(fill="x", **pad)

        self._fk_vars = []
        for i, label in enumerate(["Root (shoulder/hip):", "Mid (elbow/knee):", "End (wrist/ankle):"]):
            row = ttk.Frame(fk_frame)
            row.pack(fill="x", **pad)
            ttk.Label(row, text=label, width=20).pack(side="left")
            var = tk.StringVar()
            combo = ttk.Combobox(row, textvariable=var, values=self._controls, width=30)
            combo.pack(side="left", fill="x", expand=True)
            self._fk_vars.append(var)

        # --- Bones ---
        bones_frame = ttk.LabelFrame(dialog, text="Bones (matching FK controls)")
        bones_frame.pack(fill="x", **pad)

        self._bone_vars = []
        for i, label in enumerate(["Root bone:", "Mid bone:", "End bone:"]):
            row = ttk.Frame(bones_frame)
            row.pack(fill="x", **pad)
            ttk.Label(row, text=label, width=20).pack(side="left")
            var = tk.StringVar()
            combo = ttk.Combobox(row, textvariable=var, values=self._bones, width=30)
            combo.pack(side="left", fill="x", expand=True)
            self._bone_vars.append(var)

        # --- IK Controls ---
        ik_frame = ttk.LabelFrame(dialog, text="IK Controls")
        ik_frame.pack(fill="x", **pad)

        row = ttk.Frame(ik_frame)
        row.pack(fill="x", **pad)
        ttk.Label(row, text="IK Control:", width=20).pack(side="left")
        self._ik_var = tk.StringVar()
        ik_combo = ttk.Combobox(row, textvariable=self._ik_var, values=self._controls, width=30)
        ik_combo.pack(side="left", fill="x", expand=True)
        ik_combo.bind("<<ComboboxSelected>>", self._on_ik_selected)

        row = ttk.Frame(ik_frame)
        row.pack(fill="x", **pad)
        ttk.Label(row, text="Pole Control:", width=20).pack(side="left")
        self._pole_var = tk.StringVar()
        ttk.Combobox(row, textvariable=self._pole_var, values=self._controls, width=30).pack(side="left", fill="x", expand=True)

        row = ttk.Frame(ik_frame)
        row.pack(fill="x", **pad)
        ttk.Label(row, text="IK/FK Switch:", width=20).pack(side="left")
        self._switch_var = tk.StringVar()
        ttk.Combobox(row, textvariable=self._switch_var, values=self._controls, width=30).pack(side="left", fill="x", expand=True)

        # --- Switch Values ---
        switch_frame = ttk.LabelFrame(dialog, text="Switch Values")
        switch_frame.pack(fill="x", **pad)

        row = ttk.Frame(switch_frame)
        row.pack(fill="x", **pad)
        ttk.Label(row, text="IK Value:", width=15).pack(side="left")
        self._ik_value_var = tk.DoubleVar(value=0.0)
        ttk.Entry(row, textvariable=self._ik_value_var, width=10).pack(side="left")
        ttk.Label(row, text="  FK Value:", width=10).pack(side="left")
        self._fk_value_var = tk.DoubleVar(value=1.0)
        ttk.Entry(row, textvariable=self._fk_value_var, width=10).pack(side="left")
        ttk.Label(row, text="  Type:").pack(side="left")
        self._switch_type_var = tk.StringVar(value="bool")
        ttk.Combobox(row, textvariable=self._switch_type_var, values=["bool", "int", "float"], width=8).pack(side="left")

        # --- Rotation Offset ---
        offset_frame = ttk.LabelFrame(dialog, text="IK Rotation Offset")
        offset_frame.pack(fill="x", **pad)

        row = ttk.Frame(offset_frame)
        row.pack(fill="x", **pad)
        self._offset_var = tk.StringVar(value="[0.0, 0.0, 0.0, 1.0]")
        ttk.Entry(row, textvariable=self._offset_var, width=40).pack(side="left", fill="x", expand=True)
        ttk.Button(row, text="Compute", command=self._compute_offset).pack(side="left", padx=(4, 0))

        ttk.Label(offset_frame, text="Pose the limb so IK matches FK, then click Compute", font=("", 8)).pack(**pad)

        # --- Buttons ---
        btn_frame = ttk.Frame(dialog)
        btn_frame.pack(fill="x", **pad)

        ttk.Button(btn_frame, text="Save Limb", command=self._save).pack(side="right", padx=2)
        ttk.Button(btn_frame, text="Cancel", command=self._dialog.destroy).pack(side="right", padx=2)

        # --- Status ---
        self._status_var = tk.StringVar(value="Fill in the fields and click Save")
        ttk.Label(dialog, textvariable=self._status_var, anchor="w").pack(fill="x", **pad)

    def _on_ik_selected(self, event=None) -> None:
        """Auto-detect the switch control when IK control is selected."""
        ik_ctrl = self._ik_var.get()
        if ik_ctrl:
            switch = find_switch_control(self._ctx, ik_ctrl)
            if switch:
                self._switch_var.set(switch)
                self._status_var.set(f"Auto-detected switch: {switch}")

    def _compute_offset(self) -> None:
        """Compute the IK rotation offset from current pose."""
        ik_ctrl = self._ik_var.get()
        end_bone = self._bone_vars[2].get()

        if not ik_ctrl or not end_bone:
            self._status_var.set("Select IK control and end bone first")
            return

        try:
            offset = compute_ik_rotation_offset(self._ctx, ik_ctrl, end_bone)
            self._offset_var.set(f"[{offset[0]:.6f}, {offset[1]:.6f}, {offset[2]:.6f}, {offset[3]:.6f}]")
            self._status_var.set("Rotation offset computed")
        except Exception as exc:
            self._status_var.set(f"Error: {exc}")

    def _save(self) -> None:
        """Save the limb configuration."""
        key = self._key_var.get().strip()
        if not key:
            self._status_var.set("Limb key is required")
            return

        fk_controls = [v.get() for v in self._fk_vars]
        bones = [v.get() for v in self._bone_vars]

        if not all(fk_controls) or not all(bones):
            self._status_var.set("All FK controls and bones are required")
            return

        ik_ctrl = self._ik_var.get()
        pole_ctrl = self._pole_var.get()
        switch_ctrl = self._switch_var.get()

        if not ik_ctrl or not pole_ctrl or not switch_ctrl:
            self._status_var.set("IK, pole, and switch controls are required")
            return

        # Parse offset
        try:
            offset_str = self._offset_var.get().strip()
            offset = eval(offset_str)  # Safe since it's user input for their own config
            if not isinstance(offset, list) or len(offset) != 4:
                raise ValueError("Offset must be [x, y, z, w]")
        except Exception as exc:
            self._status_var.set(f"Invalid offset: {exc}")
            return

        limb = LimbConfig(
            label=self._label_var.get(),
            fk_controls=fk_controls,
            ik_control=ik_ctrl,
            pole_control=pole_ctrl,
            ikfk_switch_control=switch_ctrl,
            bones=bones,
            ik_value=self._ik_value_var.get(),
            fk_value=self._fk_value_var.get(),
            pole_offset=50.0,
            fk_control_type="world_transform",
            ik_control_type="world_transform",
            pole_control_type="vector",
            switch_type=self._switch_type_var.get(),
            ik_rotation_offset=offset,
        )

        self._config.limbs[key] = limb

        try:
            save_config(self._config)
            self._status_var.set(f"Saved limb '{key}'")
            self._on_save()
            self._dialog.destroy()
        except Exception as exc:
            self._status_var.set(f"Save error: {exc}")


# ---------------------------------------------------------------------------
# Main Window
# ---------------------------------------------------------------------------

class IKFKSnapperWindow:
    """IK/FK Snapper UI built with tkinter."""

    def __init__(self) -> None:
        self._config: Optional[SnapperConfig] = None
        self._limb_widgets: list = []

        self._root = tk.Toplevel()
        self._root.title("IK/FK Snapper")
        self._root.minsize(420, 300)
        self._root.attributes("-topmost", True)
        self._root.protocol("WM_DELETE_WINDOW", self._on_close)

        self._build_ui()
        self._load_default_config()

    # -----------------------------------------------------------------------
    # UI construction
    # -----------------------------------------------------------------------

    def _build_ui(self) -> None:
        root = self._root
        pad = {"padx": 5, "pady": 3}

        # --- Config section ---
        cfg_frame = ttk.LabelFrame(root, text="Configuration")
        cfg_frame.pack(fill="x", **pad)

        cfg_inner = ttk.Frame(cfg_frame)
        cfg_inner.pack(fill="x", **pad)

        self._config_path_var = tk.StringVar()
        config_entry = ttk.Entry(cfg_inner, textvariable=self._config_path_var)
        config_entry.pack(side="left", fill="x", expand=True, padx=(0, 4))

        ttk.Button(cfg_inner, text="Browse", command=self._browse_config).pack(
            side="left", padx=(0, 4)
        )
        ttk.Button(cfg_inner, text="Reload", command=self._reload_config).pack(
            side="left"
        )

        # --- Control Rig selector ---
        rig_frame = ttk.LabelFrame(root, text="Control Rig")
        rig_frame.pack(fill="x", **pad)

        rig_inner = ttk.Frame(rig_frame)
        rig_inner.pack(fill="x", **pad)

        self._rig_combo = ttk.Combobox(rig_inner, state="readonly", width=35)
        self._rig_combo.pack(side="left", fill="x", expand=True, padx=(0, 4))

        ttk.Button(rig_inner, text="Refresh", command=self._refresh_rigs).pack(
            side="left"
        )

        # --- Frame range section ---
        range_frame = ttk.LabelFrame(root, text="Frame Range")
        range_frame.pack(fill="x", **pad)

        range_inner = ttk.Frame(range_frame)
        range_inner.pack(fill="x", **pad)

        self._use_range_var = tk.BooleanVar(value=False)
        ttk.Checkbutton(
            range_inner, text="Use Range", variable=self._use_range_var
        ).pack(side="left", padx=(0, 8))

        ttk.Label(range_inner, text="Start:").pack(side="left")
        self._start_frame_var = tk.IntVar(value=0)
        ttk.Spinbox(
            range_inner,
            textvariable=self._start_frame_var,
            from_=-99999,
            to=99999,
            width=7,
        ).pack(side="left", padx=(0, 8))

        ttk.Label(range_inner, text="End:").pack(side="left")
        self._end_frame_var = tk.IntVar(value=100)
        ttk.Spinbox(
            range_inner,
            textvariable=self._end_frame_var,
            from_=-99999,
            to=99999,
            width=7,
        ).pack(side="left", padx=(0, 8))

        ttk.Button(
            range_inner, text="From Sequencer", command=self._fill_range_from_sequencer
        ).pack(side="left")

        # --- Limbs section (populated dynamically) ---
        self._limbs_frame = ttk.LabelFrame(root, text="Limbs")
        self._limbs_frame.pack(fill="x", **pad)

        # Add "Setup New Limb" button
        setup_row = ttk.Frame(self._limbs_frame)
        setup_row.pack(fill="x", padx=5, pady=2)
        ttk.Button(setup_row, text="+ Setup New Limb", command=self._open_setup_wizard).pack(side="left")

        # --- Progress bar ---
        self._progress_var = tk.IntVar(value=0)
        self._progress_bar = ttk.Progressbar(
            root, variable=self._progress_var, maximum=100
        )
        # Hidden by default — pack only when needed

        # --- Status label ---
        self._status_var = tk.StringVar(value="Ready")
        ttk.Label(root, textvariable=self._status_var, anchor="w").pack(
            fill="x", **pad
        )

    # -----------------------------------------------------------------------
    # Rig selector helpers
    # -----------------------------------------------------------------------

    def _refresh_rigs(self) -> None:
        """Populate the Control Rig dropdown from the active sequence."""
        names = list_control_rigs()
        if not names:
            self._rig_combo["values"] = []
            self._rig_combo.set("")
            self._set_status("No control rigs found — open a sequence first")
            return

        self._rig_combo["values"] = names
        # Keep current selection if still valid, otherwise pick first
        current = self._rig_combo.get()
        if current not in names:
            self._rig_combo.current(0)
        self._set_status(f"Found {len(names)} control rig(s)")

    def _selected_rig_index(self) -> int:
        """Return the index of the currently selected control rig."""
        values = self._rig_combo["values"]
        current = self._rig_combo.get()
        if values and current in values:
            return list(values).index(current)
        return 0

    # -----------------------------------------------------------------------
    # Config helpers
    # -----------------------------------------------------------------------

    def _load_default_config(self) -> None:
        path = default_config_path()
        self._config_path_var.set(path)
        self._reload_config()
        self._refresh_rigs()

    def _browse_config(self) -> None:
        path = filedialog.askopenfilename(
            title="Select limb_config.json",
            filetypes=[("JSON Files", "*.json"), ("All Files", "*.*")],
        )
        if path:
            self._config_path_var.set(path)
            self._reload_config()

    def _reload_config(self) -> None:
        path = self._config_path_var.get().strip()
        if not path or not os.path.isfile(path):
            self._set_status("Config file not found")
            return

        try:
            self._config = load_config(path)
        except Exception as exc:
            self._set_status(f"Config error: {exc}")
            self._config = None
            self._clear_limb_buttons()
            return

        self._rebuild_limb_buttons()
        self._set_status(f"Loaded {len(self._config.limbs)} limb(s)")

    def _open_setup_wizard(self) -> None:
        """Open the limb setup wizard dialog."""
        try:
            ctx = SnapContext.from_editor(self._selected_rig_index())
        except RuntimeError as exc:
            self._set_status(str(exc))
            return

        if self._config is None:
            self._set_status("No config loaded")
            return

        LimbSetupWizard(self._root, ctx, self._config, self._reload_config)

    def _clear_limb_buttons(self) -> None:
        for w in self._limb_widgets:
            w.destroy()
        self._limb_widgets.clear()

    def _rebuild_limb_buttons(self) -> None:
        self._clear_limb_buttons()
        if self._config is None:
            return

        for key, limb in self._config.limbs.items():
            row = ttk.Frame(self._limbs_frame)
            row.pack(fill="x", padx=5, pady=2)

            ttk.Label(row, text=limb.label, width=12).pack(side="left")

            # Use default-argument capture to bind the current key
            fk_btn = ttk.Button(
                row,
                text="FK -> IK",
                command=lambda k=key: self._on_snap(k, "fk_to_ik"),
            )
            fk_btn.pack(side="left", padx=(4, 2))

            ik_btn = ttk.Button(
                row,
                text="IK -> FK",
                command=lambda k=key: self._on_snap(k, "ik_to_fk"),
            )
            ik_btn.pack(side="left", padx=2)

            self._limb_widgets.append(row)

    # -----------------------------------------------------------------------
    # Frame range helpers
    # -----------------------------------------------------------------------

    def _fill_range_from_sequencer(self) -> None:
        try:
            seq_lib = unreal.LevelSequenceEditorBlueprintLibrary
            seq = seq_lib.get_focused_level_sequence()
            if seq is None:
                self._set_status("No sequence focused in Sequencer")
                return

            playback_range = seq.get_playback_range()
            start = playback_range.get_start_frame()
            end = playback_range.get_end_frame()
            self._start_frame_var.set(start)
            self._end_frame_var.set(end)
            self._use_range_var.set(True)
            self._set_status(f"Range set to {start} - {end}")
        except Exception as exc:
            self._set_status(f"Could not read range: {exc}")

    def _current_frame(self) -> int:
        return int(unreal.LevelSequenceEditorBlueprintLibrary.get_current_time())

    # -----------------------------------------------------------------------
    # Snap dispatch
    # -----------------------------------------------------------------------

    def _on_snap(self, limb_key: str, direction: str) -> None:
        if self._config is None:
            self._set_status("No config loaded")
            return

        limb = self._config.limbs.get(limb_key)
        if limb is None:
            self._set_status(f"Unknown limb: {limb_key}")
            return

        try:
            ctx = SnapContext.from_editor(self._selected_rig_index())
        except RuntimeError as exc:
            self._set_status(str(exc))
            return

        use_range = self._use_range_var.get()

        try:
            if use_range:
                start = self._start_frame_var.get()
                end = self._end_frame_var.get()
                total = end - start + 1
                self._progress_bar.configure(maximum=total)
                self._progress_var.set(0)
                self._progress_bar.pack(fill="x", padx=5, pady=3)

                arrow = "FK->IK" if direction == "fk_to_ik" else "IK->FK"
                self._set_status(f"{limb.label}: {arrow} snapping {total} frames...")
                self._set_buttons_enabled(False)

                def on_done(lbl=limb.label, a=arrow, s=start, e=end):
                    self._progress_bar.pack_forget()
                    self._set_status(f"{lbl}: {a} snapped frames {s}-{e}")
                    self._set_buttons_enabled(True)

                if direction == "fk_to_ik":
                    snap_fk_to_ik_range(
                        ctx, limb, start, end,
                        progress_cb=self._update_progress,
                        done_cb=on_done,
                    )
                else:
                    snap_ik_to_fk_range(
                        ctx, limb, start, end,
                        progress_cb=self._update_progress,
                        done_cb=on_done,
                    )
            else:
                frame = self._current_frame()
                if direction == "fk_to_ik":
                    snap_fk_to_ik_at_frame(ctx, limb, frame)
                else:
                    snap_ik_to_fk_at_frame(ctx, limb, frame)

                arrow = "FK->IK" if direction == "fk_to_ik" else "IK->FK"
                self._set_status(
                    f"{limb.label}: {arrow} snapped at frame {frame}"
                )

        except Exception:
            self._set_status(f"Error: {traceback.format_exc()}")
            self._progress_bar.pack_forget()
            self._set_buttons_enabled(True)

    # -----------------------------------------------------------------------
    # Misc helpers
    # -----------------------------------------------------------------------

    def _set_buttons_enabled(self, enabled: bool) -> None:
        state = "normal" if enabled else "disabled"
        for row in self._limb_widgets:
            for child in row.winfo_children():
                if isinstance(child, ttk.Button):
                    child.configure(state=state)

    def _update_progress(self, current: int, total: int) -> None:
        self._progress_var.set(current)
        try:
            self._root.update_idletasks()
        except tk.TclError:
            pass

    def _set_status(self, text: str) -> None:
        self._status_var.set(text)
        unreal.log(f"[IKFKSnapper] {text}")

    def _on_close(self) -> None:
        global _window_instance
        self._root.destroy()
        self._root = None
        _window_instance = None

    def show(self) -> None:
        if self._root is not None:
            self._root.deiconify()
            self._root.lift()
            self._root.focus_force()


# ---------------------------------------------------------------------------
# Tk root management — must exist before Toplevel
# ---------------------------------------------------------------------------
_tk_root: Optional[tk.Tk] = None


def _ensure_tk_root() -> tk.Tk:
    """Return the hidden Tk root, creating it if needed."""
    global _tk_root
    if _tk_root is None:
        _tk_root = tk.Tk()
        _tk_root.withdraw()  # hide the root window
    return _tk_root


# ---------------------------------------------------------------------------
# Public entry point
# ---------------------------------------------------------------------------

def show_window() -> IKFKSnapperWindow:
    """Show (or re-focus) the IK/FK Snapper window."""
    global _window_instance

    _ensure_tk_root()
    _register_tick()

    if _window_instance is not None and _window_instance._root is not None:
        _window_instance.show()
        return _window_instance

    _window_instance = IKFKSnapperWindow()
    return _window_instance
