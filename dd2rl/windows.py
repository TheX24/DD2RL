"""Windows: a ViGEm Xbox 360 pad (vgamepad) and key blocking (keyboard)."""

from .mapping import PadState

# Key names the `keyboard` package uses where they differ from DD2RL's.
_NAMES = {"LSHIFT": "left shift", "RSHIFT": "right shift", "LCTRL": "left ctrl",
          "RCTRL": "right ctrl", "LALT": "left alt", "RALT": "right alt", "WIN": "left windows",
          "CAPSLOCK": "caps lock", "DEL": "delete", "PGUP": "page up", "PGDN": "page down",
          "INS": "insert", "PRTSC": "print screen", "APP": "menu",
          # scan codes: by character these could block a different key
          "<": 86, "#": 43, "RO": 115, "YEN": 125}

_BUTTONS = {"A": "A", "B": "B", "X": "X", "Y": "Y", "LB": "LEFT_SHOULDER", "RB": "RIGHT_SHOULDER",
            "START": "START", "BACK": "BACK", "L3": "LEFT_THUMB", "R3": "RIGHT_THUMB",
            "DPAD_UP": "DPAD_UP", "DPAD_DOWN": "DPAD_DOWN", "DPAD_LEFT": "DPAD_LEFT",
            "DPAD_RIGHT": "DPAD_RIGHT"}


class KeyBlocker:
    problem = ""

    def __init__(self):
        try:
            import keyboard
        except ImportError as error:
            raise RuntimeError('the "keyboard" package is missing. Run: pip install keyboard') from error
        self._keyboard = keyboard
        self._blocked = {}  # key name -> unblock function

    def set_blocked(self, keys) -> None:
        keys = set(keys) - {"FN"}
        for key in set(self._blocked) - keys:
            self._blocked.pop(key)()
        for key in keys - set(self._blocked):
            try:
                name = _NAMES.get(key, key.lower())
                self._keyboard.block_key(name)
                self._blocked[key] = lambda name=name: self._keyboard.unblock_key(name)
            except (ValueError, KeyError) as error:
                self.problem = f"Could not block {key}: {error}"
                self._blocked[key] = lambda: None

    def close(self) -> None:
        self.set_blocked(())


class Gamepad:
    def __init__(self):
        try:
            import vgamepad
        except Exception as error:  # also raised when the ViGEmBus driver is missing
            raise RuntimeError(f"vgamepad is not working ({error}). "
                               "Install it and the ViGEmBus driver.") from error
        self._vg = vgamepad
        self._pad = vgamepad.VX360Gamepad()

    def update(self, state: PadState) -> None:
        pad = self._pad
        pad.left_joystick_float(state.lx, state.ly)
        pad.right_joystick_float(state.rx, state.ry)
        pad.left_trigger_float(state.lt)
        pad.right_trigger_float(state.rt)
        for name, constant in _BUTTONS.items():
            button = getattr(self._vg.XUSB_BUTTON, f"XUSB_GAMEPAD_{constant}")
            (pad.press_button if name in state.buttons else pad.release_button)(button=button)
        pad.update()

    def close(self) -> None:
        self._pad.reset()
        self._pad.update()
