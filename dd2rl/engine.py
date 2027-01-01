"""The background loop: read the keyboard, drive the pad, block the mapped keys.

The window never receives calls from this thread. It asks for a snapshot instead.
"""

import threading
import time
from dataclasses import dataclass

from .keys import G75, SLOT_COUNT, Layout
from .mapping import PadState, build_state, is_pressed
from .profile import Profile

POLL_PAUSE = 0.005       # between reads, as DD2RL 1.x did
LOST_AFTER = 1.0         # seconds without an answer before reconnecting
RECONNECT_EVERY = 1.0
RETRY_BLOCKER_EVERY = 3.0  # the event devices can show up after the keyboard does


@dataclass(frozen=True)
class Snapshot:
    connected: bool
    has_pad: bool          # False when the virtual controller could not be made
    enabled: bool
    travel: tuple          # mm per key slot
    problems: tuple        # messages for the user
    presses: int           # counts new key presses
    last_pressed: str      # name of the newest one
    model: str             # keyboard model, "" when none is connected
    layout: Layout         # which key is in which slot
    limit_mm: float        # deepest travel this keyboard reports


class Engine(threading.Thread):
    def __init__(self, profile: Profile, open_keyboard, create_pad, create_blocker):
        super().__init__(daemon=True)
        self._open_keyboard = open_keyboard
        self._create_pad = create_pad
        self._create_blocker = create_blocker
        self._lock = threading.Lock()
        self._quit = threading.Event()
        self._profile = profile.copy(profile.name)
        self._enabled = False
        self._capturing = False
        self._problems = {}
        self._keyboard = None
        self._blocker = None
        self._blocker_tried = 0.0
        self._pad = None
        self._pad_state = PadState()
        self._travel = (0.0,) * SLOT_COUNT
        self._down = [False] * SLOT_COUNT
        self._presses = 0
        self._last_pressed = ""

    # --- called from the window -------------------------------------------

    def set_profile(self, profile: Profile) -> None:
        with self._lock:
            self._profile = profile.copy(profile.name)

    def set_enabled(self, enabled: bool) -> None:
        with self._lock:
            self._enabled = enabled and self._keyboard is not None and self._pad is not None

    def set_capturing(self, capturing: bool) -> None:
        """While the window waits for a key to bind, the pad stays neutral."""
        with self._lock:
            self._capturing = capturing

    def snapshot(self) -> Snapshot:
        with self._lock:
            keyboard = self._keyboard
            return Snapshot(keyboard is not None, self._pad is not None, self._enabled, self._travel,
                            tuple(self._problems.values()), self._presses, self._last_pressed,
                            keyboard.name if keyboard else "",
                            keyboard.layout if keyboard else G75,
                            keyboard.limit_mm if keyboard else 4.0)

    def stop(self) -> None:
        self._quit.set()
        if self.is_alive():
            self.join(timeout=3)

    # --- the loop ------------------------------------------------------------

    def run(self) -> None:
        last_answer = 0.0
        try:
            self._make_pad()
            while not self._quit.is_set():
                if self._keyboard is None:
                    if self._connect():
                        last_answer = time.monotonic()
                    else:
                        self._quit.wait(RECONNECT_EVERY)
                    continue
                try:
                    travel = self._keyboard.read_travel()
                except (OSError, ValueError):
                    self._disconnect()
                    continue
                if travel is None:
                    if time.monotonic() - last_answer > LOST_AFTER:
                        self._disconnect()
                    elif time.monotonic() - last_answer > 0.25:
                        self._output(PadState())  # never leave inputs held on silence
                    continue
                last_answer = time.monotonic()
                if not self._blocker and last_answer - self._blocker_tried > RETRY_BLOCKER_EVERY:
                    self._make_blocker()
                self.step(travel)
                self._quit.wait(POLL_PAUSE)
        except Exception as error:  # report it instead of dying silently
            self._problem("crash", f"DD2RL stopped working: {error}. Restart it.")
        finally:
            self._disconnect()
            if self._pad:
                self._pad.close()
                self._pad = None

    def step(self, travel) -> None:
        """Handle one reading of the keyboard."""
        with self._lock:
            profile, capturing = self._profile, self._capturing
            layout, limit = self._keyboard.layout, self._keyboard.limit_mm
            toggle_slot = layout.slot_of(profile.toggle_key)
            self._travel = tuple(travel)
            toggled = False
            for slot, mm in enumerate(travel):
                down = is_pressed(mm, self._down[slot], limit)
                if down and not self._down[slot]:
                    self._presses += 1
                    self._last_pressed = layout.name_of(slot)
                    toggled |= slot == toggle_slot
                self._down[slot] = down
            if toggled and not capturing and self._pad is not None:
                self._enabled = not self._enabled
            active = self._enabled and not capturing
        self._output(build_state(profile, travel, self._pad_state, layout, limit)
                     if active else PadState())
        if self._blocker:
            mapped = {*profile.bindings, profile.toggle_key} if active else set()
            # Only block keys that really drive something on this keyboard.
            blocked = {key for key in mapped if layout.slot_of(key) is not None}
            self._blocker.set_blocked(blocked)
            problem = self._blocker.problem
            if problem:
                self._problem("blocker", problem)

    # --- helpers ------------------------------------------------------------

    def _problem(self, source: str, message: str = "") -> None:
        with self._lock:
            if message:
                self._problems[source] = message
            else:
                self._problems.pop(source, None)

    def _output(self, state: PadState) -> None:
        if self._pad and state != self._pad_state:
            self._pad.update(state)
            self._pad_state = state

    def _make_pad(self) -> None:
        try:
            self._pad = self._create_pad()
        except Exception as error:
            self._problem("pad", f"Could not create the virtual controller: {error}")

    def _connect(self) -> bool:
        try:
            keyboard = self._open_keyboard()
        except Exception as error:
            self._problem("keyboard", f"Could not open the keyboard: {error}")
            return False
        if keyboard is None:
            self._problem("keyboard", "No DrunkDeer keyboard found. Plug it in.")
            return False
        self._problem("keyboard")
        with self._lock:
            self._keyboard = keyboard
        self._make_blocker()
        return True

    def _make_blocker(self) -> None:
        self._blocker_tried = time.monotonic()
        try:
            self._blocker = self._create_blocker()
            self._problem("blocker")
        except Exception as error:
            self._problem("blocker", f"Keys are not blocked in games: {error}")

    def _disconnect(self) -> None:
        if self._blocker:
            self._blocker.close()
            self._blocker = None
        self._output(PadState())
        with self._lock:
            keyboard, self._keyboard = self._keyboard, None
            self._enabled = False
            self._travel = (0.0,) * SLOT_COUNT
            self._down = [False] * SLOT_COUNT
        if keyboard:
            try:
                keyboard.close()
            except (OSError, ValueError):
                pass
