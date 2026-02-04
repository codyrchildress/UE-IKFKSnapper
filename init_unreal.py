"""Startup script — registers the IK/FK Snapper in Unreal's Tools menu.

Place this file (or its parent directory) on Unreal's Python path:
  Project Settings → Plugins → Python → Additional Paths

It runs automatically when the editor starts if named ``init_unreal.py`` and
located in a directory listed in the additional paths, or you can execute it
manually via the Python console.
"""

from __future__ import annotations

import os
import sys

# ---------------------------------------------------------------------------
# Ensure the package is importable
# ---------------------------------------------------------------------------
_THIS_DIR = os.path.dirname(os.path.abspath(__file__))
if _THIS_DIR not in sys.path:
    sys.path.insert(0, _THIS_DIR)

import unreal


# ---------------------------------------------------------------------------
# Tool-menu entry via ToolMenuEntryScript
# ---------------------------------------------------------------------------

@unreal.uclass()
class IKFKSnapperMenuEntry(unreal.ToolMenuEntryScript):
    """Menu entry that opens the IK/FK Snapper window."""

    @unreal.ufunction(override=True)
    def execute(self, context: unreal.ToolMenuContext) -> None:  # type: ignore[override]
        # Lazy import so the heavy PySide dependency is only pulled in on
        # first click.
        import ik_fk_snapper
        ik_fk_snapper.launch()

    @unreal.ufunction(override=True)
    def get_label(self, context: unreal.ToolMenuContext) -> unreal.Text:  # type: ignore[override]
        return unreal.Text("IK/FK Snapper")

    @unreal.ufunction(override=True)
    def get_tool_tip(self, context: unreal.ToolMenuContext) -> unreal.Text:  # type: ignore[override]
        return unreal.Text("Open the IK/FK Snapper window")


def _register_menu() -> None:
    """Add the menu entry under LevelEditor → Tools."""
    menus = unreal.ToolMenus.get()

    # Try the standard Tools menu first; fall back to the Python sub-menu.
    menu = menus.find_menu("LevelEditor.MainMenu.Tools")
    if menu is None:
        menu = menus.find_menu("LevelEditor.MainMenu.PythonTools")
    if menu is None:
        unreal.log_warning(
            "[IKFKSnapper] Could not find Tools or PythonTools menu. "
            "You can still run:  import ik_fk_snapper; ik_fk_snapper.launch()"
        )
        return

    entry = IKFKSnapperMenuEntry()
    entry_data = unreal.ToolMenuEntry(
        name="IKFKSnapper",
        type=unreal.MultiBlockType.MENU_ENTRY,
    )
    entry_data.set_string_command(
        type=unreal.ToolMenuStringCommandType.PYTHON,
        custom_type="",
        string="import ik_fk_snapper; ik_fk_snapper.launch()",
    )
    entry_data.set_label(unreal.Text("IK/FK Snapper"))
    entry_data.set_tool_tip(unreal.Text("Open the IK/FK Snapper window"))

    menu.add_menu_entry("", entry_data)
    menus.refresh_all_widgets()
    unreal.log("[IKFKSnapper] Menu entry registered under Tools.")


# ---------------------------------------------------------------------------
# Auto-register on import
# ---------------------------------------------------------------------------
_register_menu()
