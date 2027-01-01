"""Talking to a DrunkDeer keyboard over its vendor HID interface.

Every message uses report ID 4, so hidapi buffers start with that byte.
There are two ways a keyboard reports key travel:

  most models   ask B6 03 01, replies [4, B7, _, _, chunk, value, value, ...]
  "wide" ones   ask FD 03 01, replies [4, FD, 06, chunk, low, high, low, high, ...]

The protocol comes from DrunkDeer's web driver. Only the G75 has been tried on
real hardware.
"""

import sys
import time
from dataclasses import dataclass

from . import keys

VENDOR_ID = 0x352D
REPORT_ID = 4


@dataclass(frozen=True)
class Model:
    name: str
    layout: keys.Layout
    fine_from: int = None  # first firmware that reports 0.01 mm steps instead of 0.1 mm
    wide: bool = False     # two bytes per key, 0.005 mm steps


# Bytes 5 to 7 of the identify reply name the model.
MODELS = {
    (11, 4, 5): Model("G75", keys.G75, fine_from=13),
    (11, 4, 7): Model("G75 JP", keys.G75_JP, fine_from=6),
    (11, 1, 1): Model("A75", keys.A75, fine_from=35),
    (11, 4, 1): Model("A75", keys.A75, fine_from=35),
    (11, 4, 2): Model("A75 ISO", keys.A75, fine_from=25),
    (11, 4, 3): Model("A75 Pro", keys.A75, fine_from=17),
    (11, 4, 4): Model("A75 Ultra", keys.A75, wide=True),
    (11, 5, 4): Model("A75 Master", keys.A75, wide=True),
    (11, 6, 5): Model("X60", keys.A75, wide=True),
    (11, 2, 1): Model("G65", keys.G65, fine_from=19),
    (15, 1, 1): Model("G65", keys.G65, fine_from=19),
    (11, 2, 3): Model("G65", keys.G65, fine_from=0),
    (11, 16, 1): Model("G65", keys.G65, fine_from=0),
    (11, 18, 1): Model("G65", keys.G65, fine_from=0),
    (11, 2, 5): Model("G65 Lite", keys.G65),
    (11, 3, 1): Model("G60", keys.G60, fine_from=21),
    (11, 3, 3): Model("G60", keys.G60, fine_from=0),
    (11, 19, 1): Model("G60", keys.G60, fine_from=0),
    (11, 21, 1): Model("G60", keys.G60, fine_from=0),
}


def _request(*payload: int) -> bytes:
    return bytes([REPORT_ID, *payload]).ljust(64, b"\0")


IDENTIFY = _request(0xA0, 0x02)
READ_KEYS = _request(0xB6, 0x03, 0x01)
READ_KEYS_WIDE = _request(0xFD, 0x03, 0x01)
STOP_WIDE = _request(0xFD, 0x03, 0x00)

# chunk number -> (first slot, how many keys)
_CHUNKS = {0: (0, 59), 1: (59, 59), 2: (118, 8)}
_WIDE_CHUNKS = {0: (0, 30), 1: (30, 30), 2: (60, 30), 3: (90, 30), 4: (120, 6)}


def _hid():
    """The hidapi module to use."""
    try:
        # Linux: "hid" may be the libusb build, which reports no usage pages and
        # needs root. "hidraw" has neither problem.
        import hidraw as hid
    except ImportError:
        import hid
    return hid


def parse_chunk(data, wide: bool = False):
    """Return (chunk, first slot, raw values) for a key travel reply, else None."""
    if len(data) < 5 or data[0] != REPORT_ID:
        return None
    if wide:
        if data[1] != 0xFD or data[2] != 6 or data[3] not in _WIDE_CHUNKS:
            return None
        chunk = data[3]
        first, count = _WIDE_CHUNKS[chunk]
        raw = data[4:4 + 2 * count]
        if len(raw) < 2 * count:
            return None
        return chunk, first, [low + 256 * high for low, high in zip(raw[::2], raw[1::2])]
    if data[1] != 0xB7 or data[4] not in _CHUNKS:
        return None
    chunk = data[4]
    first, count = _CHUNKS[chunk]
    values = list(data[5:5 + count])
    if len(values) < count:
        return None
    return chunk, first, values


class Keyboard:
    """An open, identified keyboard. Read errors raise OSError or ValueError."""

    def __init__(self, device, model: Model, firmware: int):
        self._device = device
        self.model = model
        self.firmware = firmware
        self.name = model.name
        self.layout = model.layout
        fine = model.fine_from is not None and firmware >= model.fine_from
        self.unit_mm = 0.005 if model.wide else 0.01 if fine else 0.1
        # One byte of 0.01 mm steps cannot show the whole travel. DrunkDeer's
        # driver treats 2.0 mm as the bottom on those, so DD2RL does too.
        self.limit_mm = 2.0 if self.unit_mm == 0.01 else 4.0

    @classmethod
    def open(cls):
        """Return the connected keyboard, or None when there is none."""
        hid = _hid()
        failure = None
        for info in hid.enumerate(VENDOR_ID, 0):
            if info["usage_page"] != 0xFF00 or info["usage"] != 0:
                continue
            device = hid.device()
            try:
                try:
                    device.open_path(info["path"])
                except OSError as error:
                    if sys.platform == "win32":
                        raise
                    raise OSError(f"{error}. Run the Linux setup command from the README") from error
                device.set_nonblocking(True)  # timed reads still wait
                return cls.identify(device)
            except (OSError, ValueError) as error:
                device.close()
                failure = error
        if failure:
            raise failure
        return None

    @classmethod
    def identify(cls, device, timeout: float = 1.0):
        device.write(IDENTIFY)
        deadline = time.monotonic() + timeout
        while time.monotonic() < deadline:
            data = device.read(64, timeout_ms=100)
            if len(data) > 9 and data[0] == REPORT_ID and data[1] == 0xA0:
                ident = tuple(data[5:8])
                if ident not in MODELS:
                    code = "-".join(map(str, ident))
                    raise ValueError(f"this DrunkDeer model is not supported yet (ID {code})")
                return cls(device, MODELS[ident], int(f"{data[9]}{data[8]}"))
        raise OSError("the keyboard did not answer")

    def read_travel(self, timeout: float = 0.1):
        """Travel of every key in mm, or None if the keyboard did not answer in time.

        Each call sends a fresh request, so one lost reply cannot stall the caller.
        """
        wide = self.model.wide
        # Replies that arrived after an earlier timeout would pass for new ones
        # and leave every later reading one step behind.
        for _ in range(64):
            if not self._device.read(64):
                break
        if self._device.write(READ_KEYS_WIDE if wide else READ_KEYS) < 0:
            raise OSError("could not write to the keyboard")
        travel = [0.0] * keys.SLOT_COUNT
        waiting = set(_WIDE_CHUNKS if wide else _CHUNKS)
        deadline = time.monotonic() + timeout
        while waiting:
            remaining = int((deadline - time.monotonic()) * 1000)
            if remaining <= 0:
                return None
            parsed = parse_chunk(self._device.read(64, timeout_ms=remaining), wide)
            if parsed:
                chunk, first, values = parsed
                travel[first:first + len(values)] = [v * self.unit_mm for v in values]
                waiting.discard(chunk)
        return travel

    def close(self) -> None:
        try:
            if self.model.wide:
                self._device.write(STOP_WIDE)
        finally:
            self._device.close()
