"""Linux: a uinput Xbox 360 pad, and key blocking by re-typing the keyboard.

Linux cannot block single keys of a device. To block only the mapped ones, DD2RL
takes exclusive control of ("grabs") the keyboard and passes every other event
on through a second, virtual keyboard.
"""

import select
import threading

from .drunkdeer import VENDOR_ID
from .mapping import PadState

EV_SYN, EV_KEY, EV_ABS = 0, 1, 3

INSTALL_HINT = "Run the Linux setup command from the README, then restart DD2RL."

# Key name -> kernel key code (linux/input-event-codes.h). FN never reaches the OS.
KEY_CODES = {
    "ESC": 1, "1": 2, "2": 3, "3": 4, "4": 5, "5": 6, "6": 7, "7": 8, "8": 9, "9": 10, "0": 11,
    "-": 12, "=": 13, "BACKSPACE": 14, "TAB": 15, "Q": 16, "W": 17, "E": 18, "R": 19, "T": 20,
    "Y": 21, "U": 22, "I": 23, "O": 24, "P": 25, "[": 26, "]": 27, "ENTER": 28, "LCTRL": 29,
    "A": 30, "S": 31, "D": 32, "F": 33, "G": 34, "H": 35, "J": 36, "K": 37, "L": 38, ";": 39,
    "'": 40, "`": 41, "LSHIFT": 42, "\\": 43, "Z": 44, "X": 45, "C": 46, "V": 47, "B": 48,
    "N": 49, "M": 50, ",": 51, ".": 52, "/": 53, "RSHIFT": 54, "LALT": 56, "SPACE": 57,
    "CAPSLOCK": 58, "F1": 59, "F2": 60, "F3": 61, "F4": 62, "F5": 63, "F6": 64, "F7": 65,
    "F8": 66, "F9": 67, "F10": 68, "F11": 87, "F12": 88, "RCTRL": 97, "RALT": 100, "HOME": 102,
    "UP": 103, "PGUP": 104, "LEFT": 105, "RIGHT": 106, "END": 107, "DOWN": 108, "PGDN": 109,
    "DEL": 111, "WIN": 125, "<": 86, "RO": 89, "PRTSC": 99, "INS": 110, "YEN": 124, "APP": 127,
    "#": 43,
}


class KeyForwarder:
    """Decides what is grabbed and passed on. Devices are passed in, so it can be tested."""

    def __init__(self, devices, output):
        self.devices = devices
        self.output = output
        self.grabbed = False
        self.blocked = frozenset()
        self._held = set()  # codes currently down on the virtual keyboard

    def apply(self, blocked) -> None:
        blocked = frozenset(blocked)
        changed = blocked != self.blocked
        self.blocked = blocked
        if not blocked:
            self.release()
            return
        if not self.grabbed:
            self._grab()
        elif changed:
            for code in self._held & blocked:
                self._emit(EV_KEY, code, 0)
                self.output.syn()

    def _any_key_down(self) -> bool:
        return any(device.active_keys() for device in self.devices)

    def _grab(self) -> None:
        # Grabbing while a key is down would swallow its release and leave it stuck.
        if self._any_key_down():
            return
        done = []
        try:
            for device in self.devices:
                device.grab()
                done.append(device)
        except OSError:
            for device in done:
                device.ungrab()
            raise
        self.grabbed = True
        if self._any_key_down():  # pressed in between: try again later
            self.release()

    def release(self) -> None:
        if not self.grabbed:
            return
        for code in list(self._held):
            self._emit(EV_KEY, code, 0)
        self.output.syn()
        for device in self.devices:
            try:
                device.ungrab()
            except OSError:
                pass
        self.grabbed = False

    def handle(self, event) -> None:
        """Pass one event from a grabbed device on, unless its key is blocked."""
        if not self.grabbed:
            return
        if event.type == EV_SYN:
            self.output.syn()
        elif not (event.type == EV_KEY and event.code in self.blocked):
            self._emit(event.type, event.code, event.value)

    def _emit(self, kind, code, value) -> None:
        self.output.write(kind, code, value)
        if kind == EV_KEY:
            (self._held.add if value else self._held.discard)(code)


class KeyBlocker:
    """Runs a KeyForwarder on its own thread so typing never waits for the HID loop."""

    def __init__(self):
        try:
            import evdev
        except ImportError as error:
            raise RuntimeError(f"python3-evdev is not installed. {INSTALL_HINT}") from error
        devices = []
        for path in evdev.list_devices():  # lists only devices this user can open
            device = evdev.InputDevice(path)
            if device.info.vendor == VENDOR_ID and any(
                    code in KEY_CODES.values() for code in device.capabilities().get(EV_KEY, [])):
                devices.append(device)
            else:
                device.close()
        if not devices:
            raise RuntimeError(f"no permission to read the keyboard's key events. {INSTALL_HINT}")
        try:
            output = evdev.UInput.from_device(*devices, name="DD2RL pass-through keyboard")
        except Exception as error:
            for device in devices:
                device.close()
            raise RuntimeError(f"cannot create a virtual keyboard ({error}). {INSTALL_HINT}") from error
        self.problem = ""
        self._forwarder = KeyForwarder(devices, output)
        self._wanted = frozenset()
        self._quit = threading.Event()
        self._thread = threading.Thread(target=self._run, daemon=True)
        self._thread.start()

    def set_blocked(self, keys) -> None:
        self._wanted = frozenset(KEY_CODES[key] for key in keys if key in KEY_CODES)

    def _run(self) -> None:
        forwarder = self._forwarder
        by_fd = {device.fd: device for device in forwarder.devices}
        try:
            while not self._quit.is_set():
                # Drain first, so a grab or release never splits queued events.
                for fd in select.select(by_fd, [], [], 0.005)[0]:
                    for event in by_fd[fd].read():
                        forwarder.handle(event)
                forwarder.apply(self._wanted)
        except Exception as error:
            if not self._quit.is_set():
                self.problem = f"Key blocking stopped: {error}"
        finally:
            forwarder.release()  # never leave the keyboard grabbed

    def close(self) -> None:
        self._quit.set()
        self._thread.join(timeout=1)
        self._forwarder.output.close()
        for device in self._forwarder.devices:
            device.close()


# --- the virtual controller ---------------------------------------------------

# Codes and ranges match the kernel's xpad driver, so games and SDL see a real pad.
_BUTTONS = {"A": 0x130, "B": 0x131, "X": 0x133, "Y": 0x134, "LB": 0x136, "RB": 0x137,
            "BACK": 0x13A, "START": 0x13B, "L3": 0x13D, "R3": 0x13E}
_GUIDE = 0x13C
_ABS_X, _ABS_Y, _ABS_Z, _ABS_RX, _ABS_RY, _ABS_RZ, _HAT_X, _HAT_Y = 0, 1, 2, 3, 4, 5, 16, 17


def pad_events(state: PadState) -> list:
    """The full controller state as (type, code, value) events."""
    def stick(value):
        return int(round(value * 32767))

    events = [(EV_ABS, _ABS_X, stick(state.lx)), (EV_ABS, _ABS_Y, stick(-state.ly)),
              (EV_ABS, _ABS_RX, stick(state.rx)), (EV_ABS, _ABS_RY, stick(-state.ry)),
              (EV_ABS, _ABS_Z, int(round(state.lt * 255))),
              (EV_ABS, _ABS_RZ, int(round(state.rt * 255))),
              (EV_ABS, _HAT_X, ("DPAD_RIGHT" in state.buttons) - ("DPAD_LEFT" in state.buttons)),
              (EV_ABS, _HAT_Y, ("DPAD_DOWN" in state.buttons) - ("DPAD_UP" in state.buttons))]
    events += [(EV_KEY, code, int(name in state.buttons)) for name, code in _BUTTONS.items()]
    return events


class Gamepad:
    def __init__(self):
        try:
            import evdev
        except ImportError as error:
            raise RuntimeError(f"python3-evdev is not installed. {INSTALL_HINT}") from error
        stick = evdev.AbsInfo(0, -32768, 32767, 16, 128, 0)
        trigger = evdev.AbsInfo(0, 0, 255, 0, 0, 0)
        hat = evdev.AbsInfo(0, -1, 1, 0, 0, 0)
        capabilities = {
            EV_KEY: sorted([*_BUTTONS.values(), _GUIDE]),
            EV_ABS: [(_ABS_X, stick), (_ABS_Y, stick), (_ABS_Z, trigger), (_ABS_RX, stick),
                     (_ABS_RY, stick), (_ABS_RZ, trigger), (_HAT_X, hat), (_HAT_Y, hat)],
        }
        try:
            self._device = evdev.UInput(capabilities, name="Microsoft X-Box 360 pad",
                                        vendor=0x045E, product=0x028E, version=0x0114,
                                        bustype=0x03)
        except Exception as error:
            raise RuntimeError(f"{error}. {INSTALL_HINT}") from error

    def update(self, state: PadState) -> None:
        for event in pad_events(state):
            self._device.write(*event)  # the kernel drops values that did not change
        self._device.syn()

    def close(self) -> None:
        self.update(PadState())
        self._device.close()
