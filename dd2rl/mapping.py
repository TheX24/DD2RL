"""Turn key travel into a controller state. No hardware access here."""

from dataclasses import dataclass

from .keys import G75, Layout
from .profile import Profile

# A button (or the toggle key) goes down at PRESS_MM and comes up below RELEASE_MM.
# The gap stops it flickering when a finger rests right at the edge.
# Keyboards that report less travel (limit_mm) press and max out earlier.
PRESS_MM = 2.0
RELEASE_MM = 1.7

AXES = {"LS_LEFT": ("lx", -1), "LS_RIGHT": ("lx", 1), "LS_UP": ("ly", 1), "LS_DOWN": ("ly", -1),
        "RS_LEFT": ("rx", -1), "RS_RIGHT": ("rx", 1), "RS_UP": ("ry", 1), "RS_DOWN": ("ry", -1)}
TRIGGERS = {"LT": "lt", "RT": "rt"}


@dataclass(frozen=True)
class PadState:
    lx: float = 0.0  # sticks: -1..1, positive is right / up
    ly: float = 0.0
    rx: float = 0.0
    ry: float = 0.0
    lt: float = 0.0  # triggers: 0..1
    rt: float = 0.0
    buttons: frozenset = frozenset()


def depth(mm: float, profile: Profile, limit_mm: float = 4.0) -> float:
    """Analog value 0..1: zero up to the deadzone, one from the full-press point."""
    full = max(min(profile.full_press_mm, limit_mm), profile.deadzone_mm + 0.5)
    span = full - profile.deadzone_mm
    return min(max((mm - profile.deadzone_mm) / span, 0.0), 1.0)


def is_pressed(mm: float, was_pressed: bool, limit_mm: float = 4.0) -> bool:
    press = min(PRESS_MM, 0.6 * limit_mm)
    return mm >= (press - (PRESS_MM - RELEASE_MM) if was_pressed else press) - 1e-9


def build_state(profile: Profile, travel, previous: PadState = PadState(),
                layout: Layout = G75, limit_mm: float = 4.0) -> PadState:
    values = {name: 0.0 for name in ("lx", "ly", "rx", "ry", "lt", "rt")}
    buttons = set()
    for key, input_id in profile.bindings.items():
        slot = layout.slot_of(key)
        if slot is None:  # this keyboard has no such key
            continue
        mm = travel[slot]
        if input_id in AXES:
            axis, sign = AXES[input_id]
            values[axis] += sign * depth(mm, profile, limit_mm)  # opposite directions cancel
        elif input_id in TRIGGERS:
            side = TRIGGERS[input_id]
            values[side] = max(values[side], depth(mm, profile, limit_mm))
        elif is_pressed(mm, input_id in previous.buttons, limit_mm):
            buttons.add(input_id)
    clamped = {name: min(max(value, -1.0), 1.0) for name, value in values.items()}
    return PadState(buttons=frozenset(buttons), **clamped)
