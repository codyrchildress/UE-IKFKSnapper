"""IK/FK Snapper — bidirectional IK/FK snapping for Unreal Engine Control Rigs."""


def launch():
    """Open the IK/FK Snapper window.  Safe to call multiple times."""
    from .ui import show_window
    show_window()
