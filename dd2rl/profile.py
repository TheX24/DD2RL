"""Profiles: which key drives which controller input, stored as small JSON files."""

import json
import os
import re
import sys
from dataclasses import dataclass, field, replace
from pathlib import Path

from .keys import G75, SLOT_COUNT, check_key

# Controller inputs in the order the window shows them: (group, [(id, label)]).
INPUT_GROUPS = [
    ("Triggers", [("RT", "Right trigger"), ("LT", "Left trigger")]),
    ("Left stick", [("LS_LEFT", "Left"), ("LS_RIGHT", "Right"), ("LS_UP", "Up"), ("LS_DOWN", "Down"),
                    ("L3", "Click")]),
    ("Right stick", [("RS_LEFT", "Left"), ("RS_RIGHT", "Right"), ("RS_UP", "Up"), ("RS_DOWN", "Down"),
                     ("R3", "Click")]),
    ("Buttons", [("A", "A"), ("B", "B"), ("X", "X"), ("Y", "Y"), ("LB", "LB"), ("RB", "RB"),
                 ("START", "Menu / Start"), ("BACK", "View / Back")]),
    ("D-pad", [("DPAD_UP", "Up"), ("DPAD_DOWN", "Down"), ("DPAD_LEFT", "Left"),
               ("DPAD_RIGHT", "Right")]),
]
INPUTS = {input_id for _, group in INPUT_GROUPS for input_id, _ in group}


@dataclass
class Profile:
    name: str
    bindings: dict = field(default_factory=dict)  # key name -> input id
    toggle_key: str = "END"
    deadzone_mm: float = 0.2    # travel below this reads as not pressed
    full_press_mm: float = 3.2  # travel at which an analog input is at 100%

    def __post_init__(self):
        for key, input_id in self.bindings.items():
            check_key(key)
            if input_id not in INPUTS:
                raise ValueError(f'"{input_id}" is not a controller input')
        check_key(self.toggle_key)
        self.deadzone_mm = min(max(float(self.deadzone_mm), 0.0), 2.0)
        self.full_press_mm = min(max(float(self.full_press_mm), self.deadzone_mm + 0.5), 4.0)

    def keys_for(self, input_id: str) -> list:
        return [key for key, bound in self.bindings.items() if bound == input_id]

    def bind(self, input_id: str, key: str) -> None:
        """Make key the only key for input_id. A key drives one input at a time."""
        check_key(key)
        self.unbind(input_id)
        self.bindings[key] = input_id
        if self.toggle_key == key:
            self.toggle_key = "END" if key != "END" else "DEL"
            self.bindings.pop(self.toggle_key, None)

    def unbind(self, input_id: str) -> None:
        self.bindings = {k: v for k, v in self.bindings.items() if v != input_id}

    def set_toggle_key(self, key: str) -> None:
        check_key(key)
        self.bindings.pop(key, None)
        self.toggle_key = key

    def copy(self, name: str) -> "Profile":
        return replace(self, name=name, bindings=dict(self.bindings))

    def to_dict(self) -> dict:
        return {"name": self.name, "toggle_key": self.toggle_key,
                "deadzone_mm": round(self.deadzone_mm, 2),
                "full_press_mm": round(self.full_press_mm, 2), "bindings": self.bindings}


# --- DD2RL 1.x config files -------------------------------------------------

_OLD_INPUTS = {
    "RIGHT_TRIGGER": "RT", "LEFT_TRIGGER": "LT",
    "A_BUTTON": "A", "B_BUTTON": "B", "X_BUTTON": "X", "Y_BUTTON": "Y",
    "LEFT_BUMPER": "LB", "RIGHT_BUMPER": "RB", "START_BUTTON": "START", "BACK_BUTTON": "BACK",
    "LEFT_STICK_CLICK": "L3", "RIGHT_STICK_CLICK": "R3",
    "DPAD_UP": "DPAD_UP", "DPAD_DOWN": "DPAD_DOWN", "DPAD_LEFT": "DPAD_LEFT",
    "DPAD_RIGHT": "DPAD_RIGHT",
}
for _stick, _short in (("LEFT", "LS"), ("RIGHT", "RS")):
    for _sign, _axis, _direction in (("NEGATIVE", "X", "LEFT"), ("POSITIVE", "X", "RIGHT"),
                                     ("POSITIVE", "Y", "UP"), ("NEGATIVE", "Y", "DOWN")):
        _OLD_INPUTS[f"{_stick}_STICK_{_axis}_{_sign}"] = f"{_short}_{_direction}"
        _OLD_INPUTS[f"{_stick}_STICK_{_axis}_{_sign}_BUTTON"] = f"{_short}_{_direction}"

_OLD_KEYS = {
    "SHF_L": "LSHIFT", "SHF_R": "RSHIFT", "CTRL_L": "LCTRL", "CTRL_R": "RCTRL",
    "ALT_L": "LALT", "ALT_R": "RALT", "WIN_L": "WIN", "FN1": "FN",
    "ARR_UP": "UP", "ARR_L": "LEFT", "ARR_DW": "DOWN", "ARR_R": "RIGHT",
    "RETURN": "ENTER", "BACK": "BACKSPACE", "CAPS": "CAPSLOCK",
    "FN2": "RCTRL", "EUR_K42": "#", "EUR_K45": "<",
    "MINUS": "-", "PLUS": "=", "BRKTS_L": "[", "BRKTS_R": "]", "SLASH_K29": "\\",
    "COLON": ";", "QOTATN": "'", "COMMA": ",", "PERIOD": ".", "VIRGUE": "/", "SWUNG": "`",
}


def from_legacy(data: dict, name: str) -> Profile:
    """Convert a 1.x config. Its drunkdeer_index values are one higher than the slot."""
    mappings = data.get("controller_mappings", {})
    bindings = {}
    for mapping in [*mappings.get("analog", {}).values(), *mappings.get("buttons", {}).values()]:
        input_id = _OLD_INPUTS.get(mapping.get("controller"))
        if mapping.get("drunkdeer_index") is not None:
            key = _key_for_slot(mapping["drunkdeer_index"] - 1)
        else:
            old = mapping.get("drunkdeer_key")
            key = _OLD_KEYS.get(old, old)
        if input_id and key:
            try:
                check_key(key)
            except ValueError:
                continue
            bindings[key] = input_id
    toggle = str(data.get("suppression", {}).get("toggle_key", "END")).upper()
    toggle = toggle.removeprefix("KEY_")
    try:
        check_key(toggle)
    except ValueError:
        toggle = "END"
    bindings.pop(toggle, None)
    return Profile(name=data.get("game") or name, bindings=bindings, toggle_key=toggle)


def _key_for_slot(slot: int):
    return G75.name_of(slot) if 0 <= slot < SLOT_COUNT else None  # 1.x was G75 only


def load(path: Path) -> Profile:
    """Read a profile file, old or new format. Raises ValueError with the reason."""
    try:
        data = json.loads(path.read_text(encoding="utf-8"))
        if "controller_mappings" in data:
            return from_legacy(data, path.stem)
        return Profile(name=data.get("name") or path.stem,
                       bindings=dict(data.get("bindings", {})),
                       toggle_key=data.get("toggle_key", "END"),
                       deadzone_mm=data.get("deadzone_mm", 0.2),
                       full_press_mm=data.get("full_press_mm", 3.2))
    except (OSError, AttributeError, TypeError, ValueError) as error:  # ValueError: bad JSON too
        raise ValueError(f"{path.name}: {error}") from error


# --- Where profiles live ----------------------------------------------------

BUILT_IN_DIR = Path(__file__).resolve().parent.parent / "profiles"


def config_dir() -> Path:
    if sys.platform == "win32":
        base = Path(os.environ.get("APPDATA", Path.home()))
    else:
        base = Path(os.environ.get("XDG_CONFIG_HOME") or Path.home() / ".config")
    return base / "dd2rl"


def _write_json(path: Path, data: dict) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    temporary = path.with_suffix(".tmp")
    temporary.write_text(json.dumps(data, indent=2) + "\n", encoding="utf-8")
    temporary.replace(path)


def _file_name(name: str) -> str:
    return (re.sub(r"[^\w]+", "-", name.lower()).strip("-") or "profile") + ".json"


class Store:
    """The user's profiles and which one was used last."""

    def __init__(self, root: Path = None, built_in: Path = BUILT_IN_DIR):
        self.root = root or config_dir()
        self.folder = self.root / "profiles"
        self.errors = []  # files that could not be read
        self._paths = {}
        self.profiles = {}
        if not self.folder.is_dir():
            self.folder.mkdir(parents=True)
            for source in sorted(built_in.glob("*.json")):
                (self.folder / source.name).write_text(source.read_text(encoding="utf-8"),
                                                       encoding="utf-8")
        for path in sorted(self.folder.glob("*.json")):
            try:
                profile = load(path)
            except ValueError as error:
                self.errors.append(str(error))
                continue
            while profile.name in self.profiles:
                profile.name += " (2)"
            self.profiles[profile.name] = profile
            self._paths[profile.name] = path
        if not self.profiles:
            self.save(Profile(name="Default"))

    @property
    def last(self) -> Profile:
        try:
            name = json.loads((self.root / "settings.json").read_text(encoding="utf-8"))["last"]
            return self.profiles[name]
        except (OSError, ValueError, KeyError, TypeError):
            return self.profiles.get("Driving") or next(iter(self.profiles.values()))

    def remember(self, name: str) -> None:
        _write_json(self.root / "settings.json", {"last": name})

    def save(self, profile: Profile) -> None:
        path = self._paths.get(profile.name)
        if path is None:
            path = self.folder / _file_name(profile.name)
            number = 2
            while path.exists():
                path = self.folder / _file_name(f"{profile.name} {number}")
                number += 1
            self._paths[profile.name] = path
        self.profiles[profile.name] = profile
        _write_json(path, profile.to_dict())

    def delete(self, name: str) -> None:
        self.profiles.pop(name, None)
        path = self._paths.pop(name, None)
        if path:
            path.unlink(missing_ok=True)
        if not self.profiles:
            self.save(Profile(name="Default"))
