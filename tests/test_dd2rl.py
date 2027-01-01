"""Run with: python3 -m unittest discover tests

No keyboard, controller or root access needed: the hardware is faked.
"""

import json
import os
import subprocess
import sys
import tempfile
import time
import unittest
from collections import namedtuple
from pathlib import Path
from types import SimpleNamespace
from unittest import mock

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from dd2rl import drunkdeer, keys, linux, windows, profile as profiles  # noqa: E402
from dd2rl.drunkdeer import MODELS, Keyboard  # noqa: E402
from dd2rl.engine import Engine  # noqa: E402
from dd2rl.mapping import PadState, build_state, depth  # noqa: E402
from dd2rl.profile import Profile, Store  # noqa: E402

G75 = keys.G75


def travel(layout=G75, **pressed):
    """travel(W=3.3) gives a full reading with that key pressed."""
    values = [0.0] * keys.SLOT_COUNT
    for name, mm in pressed.items():
        values[layout.slot_of(name)] = mm
    return values


class FakeHid:
    """A keyboard on the wire: answers each request with the matching replies."""

    def __init__(self, ident=(11, 4, 5), firmware=9, raw=None):
        self.ident, self.firmware, self.raw = ident, firmware, raw or {}
        self.queue, self.written, self.closed = [], [], False

    def write(self, data):
        self.written.append(bytes(data))
        command = data[1]
        if command == 0xA0:
            reply = [4, 0xA0, 2, 0, 0, *self.ident, self.firmware, 0]
            self.queue.append(reply)
        elif command == 0xB6:
            for chunk, (first, count) in enumerate(((0, 59), (59, 59), (118, 8))):
                values = [self.raw.get(first + i, 0) for i in range(count)]
                self.queue.append([4, 0xB7, 0, 0, chunk, *values])
        elif command == 0xFD and data[3] == 1:
            for chunk in range(5):
                count = 6 if chunk == 4 else 30
                pairs = [b for i in range(count)
                         for b in (self.raw.get(chunk * 30 + i, 0) % 256,
                                   self.raw.get(chunk * 30 + i, 0) // 256)]
                self.queue.append([4, 0xFD, 6, chunk, *pairs])
        return len(data)

    def read(self, length, timeout_ms=0):
        return self.queue.pop(0) if self.queue else []

    def set_nonblocking(self, value):
        pass

    def close(self):
        self.closed = True


class Layouts(unittest.TestCase):
    def test_g75_positions(self):
        for name, slot in {"ESC": 0, "F1": 1, "PGUP": 57, "PGDN": 78, "UP": 97, "END": 99,
                           "SPACE": 111, "RALT": 114, "LEFT": 118, "DOWN": 119, "RIGHT": 120}.items():
            self.assertEqual(G75.slot_of(name), slot, name)

    def test_other_layouts(self):
        self.assertEqual(keys.A75.slot_of("F1"), 2)
        self.assertEqual(keys.G65.slot_of("ESC"), 21)
        self.assertIsNone(keys.G60.slot_of("UP"))
        self.assertEqual(keys.A75.name_of(14), "#14")
        self.assertEqual(keys.A75.slot_of("#14"), 14)

    def test_every_name_has_a_linux_key_code(self):
        self.assertEqual(keys.ALL_NAMES - set(linux.KEY_CODES) - {"FN"}, set())


class Protocol(unittest.TestCase):
    def test_reads_travel_in_0_1_mm(self):
        keyboard = Keyboard.identify(FakeHid(raw={0: 33, 58: 10, 59: 20, 125: 5}))
        self.assertEqual((keyboard.name, keyboard.unit_mm, keyboard.limit_mm), ("G75", 0.1, 4.0))
        got = keyboard.read_travel()
        for slot, mm in {0: 3.3, 58: 1.0, 59: 2.0, 125: 0.5, 1: 0.0}.items():
            self.assertAlmostEqual(got[slot], mm)

    def test_newer_firmware_uses_0_01_mm(self):
        keyboard = Keyboard.identify(FakeHid(firmware=13, raw={44: 200}))
        self.assertEqual((keyboard.unit_mm, keyboard.limit_mm), (0.01, 2.0))
        self.assertAlmostEqual(keyboard.read_travel()[44], 2.0)

    def test_wide_format(self):
        device = FakeHid(ident=(11, 4, 4), raw={2: 660, 119: 300, 125: 1})
        keyboard = Keyboard.identify(device)
        got = keyboard.read_travel()
        self.assertEqual(keyboard.name, "A75 Ultra")
        self.assertAlmostEqual(got[2], 3.3)
        self.assertAlmostEqual(got[119], 1.5)
        self.assertAlmostEqual(got[125], 0.005)
        keyboard.close()
        self.assertEqual(device.written[-1][1:4], bytes([0xFD, 3, 0]))

    def test_every_model_identifies(self):
        for ident, model in MODELS.items():
            self.assertEqual(Keyboard.identify(FakeHid(ident=ident, firmware=99)).name, model.name)

    def test_unknown_model_and_silence_are_errors(self):
        with self.assertRaisesRegex(ValueError, "ID 11-9-9"):
            Keyboard.identify(FakeHid(ident=(11, 9, 9)))
        silent = FakeHid()
        silent.write = lambda data: len(data)
        with self.assertRaises(OSError):
            Keyboard.identify(silent, timeout=0.05)

    def test_open_picks_the_vendor_interface_through_hidraw(self):
        device, opened = FakeHid(), []
        device.open_path = opened.append
        interfaces = [{"path": b"keys", "usage_page": 1, "usage": 6},
                      {"path": b"vendor", "usage_page": 0xFF00, "usage": 0}]
        fake = SimpleNamespace(enumerate=lambda vendor, product: interfaces, device=lambda: device)
        with mock.patch.dict(sys.modules, {"hidraw": fake}):
            self.assertEqual(Keyboard.open().name, "G75")
            self.assertEqual(opened, [b"vendor"])
            interfaces.pop()
            self.assertIsNone(Keyboard.open())

    def test_lost_reply_gives_none_and_the_next_read_works(self):
        device = FakeHid(raw={1: 10})
        keyboard = Keyboard.identify(device)
        real_write = device.write
        device.write = lambda data: len(data)
        self.assertIsNone(keyboard.read_travel(timeout=0.02))
        device.write = real_write
        self.assertAlmostEqual(keyboard.read_travel()[1], 1.0)

    def test_late_replies_are_not_mistaken_for_new_ones(self):
        device = FakeHid(raw={1: 10})
        keyboard = Keyboard.identify(device)
        late, real_write = [], device.write

        def write_but_delay(data):
            real_write(data)
            late.extend(device.queue)
            device.queue.clear()
            return len(data)

        device.write = write_but_delay
        self.assertIsNone(keyboard.read_travel(timeout=0.02))
        device.write = real_write
        device.queue.extend(late)  # the old answers turn up now
        device.raw = {1: 30}
        self.assertAlmostEqual(keyboard.read_travel()[1], 3.0)

    def test_short_or_foreign_reports_are_ignored(self):
        for data in ([], [4, 0xB7, 0, 0, 0, 1], [1] * 64, [4, 0xB7, 0, 0, 7] + [0] * 59):
            self.assertIsNone(drunkdeer.parse_chunk(data))


class Profiles(unittest.TestCase):
    def test_old_config_converts(self):
        old = {"controller_mappings": {
            "analog": {"t": {"drunkdeer_key": "W", "controller": "RIGHT_TRIGGER"},
                       "l": {"drunkdeer_index": 119, "controller": "RIGHT_STICK_X_NEGATIVE"}},
            "buttons": {"b": {"drunkdeer_key": "QOTATN", "controller": "X_BUTTON"},
                        "f": {"drunkdeer_key": "F", "controller": "RIGHT_STICK_Y_NEGATIVE_BUTTON"}}},
            "suppression": {"toggle_key": "KEY_END"}}
        converted = profiles.from_legacy(old, "x")
        self.assertEqual(converted.bindings, {"W": "RT", "LEFT": "RS_LEFT", "'": "X", "F": "RS_DOWN"})
        self.assertEqual(converted.toggle_key, "END")

    def test_binding_moves_keys_and_the_toggle(self):
        p = Profile("x", {"W": "RT", "E": "B"})
        p.bind("B", "W")
        self.assertEqual(p.bindings, {"W": "B"})
        p.bind("A", "END")
        self.assertEqual(p.toggle_key, "DEL")
        p.set_toggle_key("W")
        self.assertEqual(p.bindings, {"END": "A"})

    def test_bad_values_are_rejected_or_clamped(self):
        with self.assertRaises(ValueError):
            Profile("x", {"NOPE": "A"})
        with self.assertRaises(ValueError):
            Profile("x", {"W": "NOPE"})
        p = Profile("x", deadzone_mm=9, full_press_mm=0)
        self.assertEqual((p.deadzone_mm, p.full_press_mm), (2.0, 2.5))

    def test_store_keeps_changes_and_survives_a_broken_file(self):
        with tempfile.TemporaryDirectory() as folder:
            root = Path(folder)
            store = Store(root)
            self.assertEqual(sorted(store.profiles),
                             ["Driving", "Forza Horizon 6", "The Crew Motorfest"])
            self.assertEqual(store.last.name, "Driving")
            p = store.profiles["Driving"].copy("Rally: Night/2")
            p.bind("A", "J")
            store.save(p)
            store.remember(p.name)
            (root / "profiles" / "broken.json").write_text("{")
            again = Store(root)
            self.assertEqual(again.last.bindings["J"], "A")
            self.assertEqual(len(again.errors), 1)
            again.delete(p.name)
            self.assertNotIn(p.name, Store(root).profiles)

    def test_built_in_profiles_load(self):
        for path in profiles.BUILT_IN_DIR.glob("*.json"):
            self.assertTrue(profiles.load(path).bindings, path)


class Mapping(unittest.TestCase):
    profile = Profile("x", {"W": "RT", "A": "LS_LEFT", "D": "LS_RIGHT", "SPACE": "A", "UP": "RS_UP"},
                      deadzone_mm=0.2, full_press_mm=3.2)

    def test_analog_range(self):
        self.assertEqual(depth(0.2, self.profile), 0)
        self.assertAlmostEqual(depth(1.7, self.profile), 0.5)
        self.assertEqual(depth(3.3, self.profile), 1)

    def test_sticks_triggers_and_opposites(self):
        state = build_state(self.profile, travel(W=3.3, A=3.3, UP=1.7))
        self.assertEqual((state.rt, state.lx), (1.0, -1.0))
        self.assertAlmostEqual(state.ry, 0.5)
        self.assertEqual(build_state(self.profile, travel(A=3.3, D=3.3)).lx, 0.0)

    def test_button_hysteresis(self):
        down = build_state(self.profile, travel(SPACE=2.0))
        self.assertIn("A", down.buttons)
        self.assertIn("A", build_state(self.profile, travel(SPACE=1.8), down).buttons)
        self.assertNotIn("A", build_state(self.profile, travel(SPACE=1.6), down).buttons)
        self.assertNotIn("A", build_state(self.profile, travel(SPACE=1.8)).buttons)

    def test_short_travel_keyboard_still_reaches_full(self):
        state = build_state(self.profile, travel(W=2.0, SPACE=1.3), limit_mm=2.0)
        self.assertEqual(state.rt, 1.0)
        self.assertIn("A", state.buttons)

    def test_key_the_keyboard_lacks_is_skipped(self):
        state = build_state(self.profile, travel(keys.G60, W=3.3), layout=keys.G60)
        self.assertEqual((state.rt, state.ry), (1.0, 0.0))


class Recorder:
    problem = ""

    def __init__(self):
        self.states, self.blocked, self.closed = [PadState()], frozenset(), False

    def update(self, state):
        self.states.append(state)

    def set_blocked(self, names):
        self.blocked = frozenset(names)

    def close(self):
        self.closed = True


def started_engine(p, device=None):
    """An engine connected to a fake keyboard, driven by hand with step()."""
    pad, blocker = Recorder(), Recorder()
    device = device or FakeHid()
    engine = Engine(p, lambda: Keyboard.identify(device), lambda: pad, lambda: blocker)
    engine._make_pad()
    engine._connect()
    return engine, pad, blocker


class EngineBehaviour(unittest.TestCase):
    profile = Profile("x", {"W": "RT", "PGUP": "LS_UP"})

    def test_off_until_the_toggle_key(self):
        engine, pad, blocker = started_engine(self.profile)
        engine.step(travel(W=3.3))
        self.assertEqual(pad.states[-1], PadState())
        self.assertEqual(blocker.blocked, frozenset())
        engine.step(travel(END=3.3))
        engine.step(travel(END=3.3, W=3.3))  # holding the toggle does not flip it back
        self.assertEqual(pad.states[-1].rt, 1.0)
        self.assertEqual(blocker.blocked, {"W", "PGUP", "END"})
        engine.step(travel())
        engine.step(travel(END=3.3))
        self.assertEqual((pad.states[-1], blocker.blocked), (PadState(), frozenset()))

    def test_binding_mode_keeps_the_pad_neutral(self):
        engine, pad, blocker = started_engine(self.profile)
        engine.set_enabled(True)
        engine.set_capturing(True)
        engine.step(travel(END=3.3, W=3.3))
        snapshot = engine.snapshot()
        self.assertTrue(snapshot.enabled)
        self.assertEqual((pad.states[-1], blocker.blocked), (PadState(), frozenset()))
        self.assertEqual(snapshot.presses, 2)
        engine.step(travel(J=3.3))
        self.assertEqual(engine.snapshot().last_pressed, "J")

    def test_only_blocks_keys_that_work_on_this_keyboard(self):
        engine, _, blocker = started_engine(self.profile, FakeHid(ident=(11, 4, 1)))
        engine.set_enabled(True)
        engine.step(travel(keys.A75))
        self.assertEqual(blocker.blocked, {"W"})  # the A75 tables have no PGUP or END

    def test_blocking_is_retried_until_it_works(self):
        device, attempts = FakeHid(), []

        def create_blocker():
            attempts.append(1)
            if len(attempts) == 1:
                raise RuntimeError("not ready")
            return Recorder()

        engine = Engine(self.profile, lambda: Keyboard.identify(device), Recorder, create_blocker)
        with mock.patch("dd2rl.engine.RETRY_BLOCKER_EVERY", 0.05):
            engine.start()
            self.addCleanup(engine.stop)
            self.wait(lambda: len(attempts) == 2 and not engine.snapshot().problems)

    def test_unplugging_releases_everything(self):
        device = FakeHid(raw={keys.G75.slot_of("W"): 33})
        pad, blocker = Recorder(), Recorder()
        plugged = [True]

        def open_keyboard():
            return Keyboard.identify(device) if plugged[0] else None

        engine = Engine(self.profile, open_keyboard, lambda: pad, lambda: blocker)
        engine.start()
        self.addCleanup(engine.stop)
        self.wait(lambda: engine.snapshot().connected)
        engine.set_enabled(True)
        self.wait(lambda: pad.states[-1].rt == 1.0)

        def fail(data):
            raise OSError("gone")

        plugged[0] = False
        device.write = fail
        self.wait(lambda: not engine.snapshot().connected)
        self.assertEqual(pad.states[-1], PadState())
        self.assertFalse(engine.snapshot().enabled)
        self.assertTrue(blocker.closed)
        self.wait(lambda: engine.snapshot().problems)

    def wait(self, condition, seconds=3):
        deadline = time.monotonic() + seconds
        while not condition():
            self.assertLess(time.monotonic(), deadline, "timed out")
            time.sleep(0.01)


Event = namedtuple("Event", "type code value")


class FakeDevice:
    def __init__(self):
        self.down, self.grabbed = set(), False

    def active_keys(self):
        return list(self.down)

    def grab(self):
        self.grabbed = True

    def ungrab(self):
        self.grabbed = False


class FakeOutput:
    def __init__(self):
        self.events = []

    def write(self, kind, code, value):
        self.events.append((code, value))

    def syn(self):
        pass


class Blocking(unittest.TestCase):
    W, E = linux.KEY_CODES["W"], linux.KEY_CODES["E"]

    def forwarder(self):
        device, output = FakeDevice(), FakeOutput()
        return linux.KeyForwarder([device], output), device, output

    def test_blocks_mapped_keys_and_passes_the_rest(self):
        forwarder, device, output = self.forwarder()
        forwarder.apply({self.W})
        self.assertTrue(device.grabbed)
        for code in (self.W, self.E):
            forwarder.handle(Event(linux.EV_KEY, code, 1))
        self.assertEqual(output.events, [(self.E, 1)])

    def test_waits_for_keys_to_be_up_before_grabbing(self):
        forwarder, device, _ = self.forwarder()
        device.down = {self.E}
        forwarder.apply({self.W})
        self.assertFalse(device.grabbed)
        device.down = set()
        forwarder.apply({self.W})
        self.assertTrue(device.grabbed)

    def test_never_leaves_a_key_stuck(self):
        forwarder, device, output = self.forwarder()
        forwarder.apply({self.W})
        forwarder.handle(Event(linux.EV_KEY, self.E, 1))
        forwarder.apply({self.W, self.E})  # E becomes mapped while held
        self.assertEqual(output.events[-1], (self.E, 0))
        forwarder.apply(())
        self.assertFalse(device.grabbed)
        output.events.clear()
        forwarder.apply({self.W})
        forwarder.handle(Event(linux.EV_KEY, self.E, 1))
        forwarder.apply(())
        self.assertEqual(output.events, [(self.E, 1), (self.E, 0)])


class PadEvents(unittest.TestCase):
    def test_xpad_ranges_and_directions(self):
        state = PadState(lx=-1, ly=1, rt=1, buttons=frozenset({"A", "X", "DPAD_UP", "L3"}))
        events = {(kind, code): value for kind, code, value in linux.pad_events(state)}
        self.assertEqual((events[3, 0], events[3, 1], events[3, 5]), (-32767, -32767, 255))
        self.assertEqual((events[3, 16], events[3, 17]), (0, -1))
        self.assertEqual((events[1, 0x130], events[1, 0x133], events[1, 0x134], events[1, 0x13D]),
                         (1, 1, 0, 1))


class WindowsBackend(unittest.TestCase):
    """The keyboard and vgamepad packages are faked, so this runs on any system."""

    def test_blocks_and_unblocks_keys(self):
        calls = []
        fake = SimpleNamespace(block_key=lambda name: calls.append(("block", name)),
                               unblock_key=lambda name: calls.append(("unblock", name)))
        with mock.patch.dict(sys.modules, {"keyboard": fake}):
            blocker = windows.KeyBlocker()
        blocker.set_blocked({"W", "PGUP", "FN"})
        self.assertEqual(sorted(calls), [("block", "page up"), ("block", "w")])
        calls.clear()
        blocker.close()
        self.assertEqual(sorted(calls), [("unblock", "page up"), ("unblock", "w")])

    def test_pad_gets_the_state(self):
        # The names vgamepad really has.
        names = ("DPAD_UP DPAD_DOWN DPAD_LEFT DPAD_RIGHT START BACK LEFT_THUMB RIGHT_THUMB "
                 "LEFT_SHOULDER RIGHT_SHOULDER GUIDE A B X Y").split()
        pad = mock.Mock()
        fake = SimpleNamespace(
            VX360Gamepad=lambda: pad,
            XUSB_BUTTON=SimpleNamespace(**{f"XUSB_GAMEPAD_{name}": name for name in names}))
        with mock.patch.dict(sys.modules, {"vgamepad": fake}):
            gamepad = windows.Gamepad()
        gamepad.update(PadState(lx=-1, rt=0.5, buttons=frozenset({"LB"})))
        pad.left_joystick_float.assert_called_with(-1, 0.0)
        pad.right_trigger_float.assert_called_with(0.5)
        pad.press_button.assert_called_once_with(button="LEFT_SHOULDER")

    @unittest.skipUnless(sys.platform == "win32", "needs Windows")
    def test_the_keyboard_package_knows_every_key(self):
        try:
            import keyboard
        except ImportError:
            self.skipTest("keyboard is not installed")
        for key in sorted(keys.ALL_NAMES - {"FN"}):
            with self.subTest(key=key):
                keyboard.key_to_scan_codes(windows._NAMES.get(key, key.lower()))


try:
    import PySide6  # noqa: F401
except ImportError:
    PySide6 = None


@unittest.skipUnless(PySide6, "PySide6 is not installed")
class WindowBehaviour(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        os.environ["QT_QPA_PLATFORM"] = "offscreen"
        from PySide6.QtWidgets import QApplication
        cls.app = QApplication.instance() or QApplication([])

    def setUp(self):
        from dd2rl.ui import Window
        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        self.root = Path(folder.name)
        self.store = Store(self.root)
        self.engine, _, _ = started_engine(self.store.last)
        self.window = Window(self.store, self.engine, self.store.last)
        self.addCleanup(self.window.timer.stop)

    def test_app_starts_and_quits(self):
        """Runs main() with fake hardware, in its own process."""
        script = """
from types import SimpleNamespace
from PySide6.QtCore import QTimer
from PySide6.QtWidgets import QApplication
from test_dd2rl import FakeHid, Recorder
from dd2rl import __main__ as entry, ui
from dd2rl.drunkdeer import Keyboard
entry.Keyboard = SimpleNamespace(open=lambda: Keyboard.identify(FakeHid()))
entry.backends = lambda: (Recorder, Recorder)
show = ui.Window.show
def show_then_quit(window):
    show(window)
    QTimer.singleShot(300, QApplication.instance().quit)
ui.Window.show = show_then_quit
raise SystemExit(entry.main([]))
"""
        tests = Path(__file__).resolve().parent
        env = {**os.environ, "XDG_CONFIG_HOME": str(self.root), "APPDATA": str(self.root),
               "PYTHONPATH": os.pathsep.join([str(tests), str(tests.parent)]),
               "PYTHONDONTWRITEBYTECODE": "1"}
        run = subprocess.run([sys.executable, "-c", script], env=env, capture_output=True,
                             text=True, timeout=30)
        self.assertEqual(run.returncode, 0, run.stderr)

    def cap(self, input_id):
        return self.window.pad.caps[input_id]

    def press(self, name):
        self.engine.step(travel(**{name: 3.3}))
        self.window.refresh()
        self.engine.step(travel())
        self.window.refresh()

    def test_says_so_when_there_is_no_virtual_controller(self):
        self.engine._pad = None
        self.window.refresh()
        self.assertFalse(self.window.power.isEnabled())
        self.assertEqual(self.window.status.text(), "No virtual controller")

    def test_every_input_has_its_own_cap(self):
        self.assertEqual(set(self.window.pad.caps), profiles.INPUTS)
        caps = list(self.window.pad.caps.items())
        for index, (name, cap) in enumerate(caps):
            self.assertTrue(self.window.pad.rect().contains(cap.geometry()), name)
            for other, second in caps[index + 1:]:
                self.assertFalse(cap.geometry().intersects(second.geometry()), f"{name}/{other}")

    def test_click_then_press_binds_and_saves(self):
        self.cap("B").click()
        self.press("J")
        self.assertEqual(self.cap("B").text(), "J")
        saved = json.loads((self.root / "profiles" / "driving.json").read_text())
        self.assertEqual(saved["bindings"]["J"], "B")
        self.assertNotIn("E", saved["bindings"])

    def test_the_drawn_controller_is_clickable(self):
        from PySide6.QtCore import QPoint, Qt
        from PySide6.QtTest import QTest
        from dd2rl.widgets import FACE_BUTTONS, LEFT_STICK
        pad = self.window.pad
        for point, expected in ((FACE_BUTTONS["A"], "A"), (LEFT_STICK + QPoint(0, 36), "L3")):
            QTest.mouseClick(pad, Qt.LeftButton, pos=point.toPoint())
            self.assertEqual(self.window.capture, expected)
            self.window.cancel_capture()

    def test_cancel_and_right_click_remove(self):
        from PySide6.QtCore import Qt
        from PySide6.QtTest import QTest
        self.cap("B").click()
        self.cap("B").click()
        self.press("J")
        self.assertEqual(self.cap("B").text(), "E")
        QTest.mouseClick(self.cap("B"), Qt.RightButton)
        self.assertEqual(self.cap("B").text(), "")
        self.assertNotIn("B", Store(self.root).profiles["Driving"].bindings.values())

    def test_picture_follows_the_keys_while_off(self):
        self.engine.step(travel(W=3.3, E=1.7))
        self.window.refresh()
        self.assertEqual((self.window.pad.state.rt, self.cap("RT").level), (1.0, 1.0))
        self.assertAlmostEqual(self.cap("B").level, 0.5)
        self.assertEqual(self.window.ruler.depth, 3.3)
        self.assertFalse(self.engine.snapshot().enabled)

    def test_toggle_key_and_travel_ruler(self):
        from PySide6.QtCore import QPoint, Qt
        from PySide6.QtTest import QTest
        self.window.toggle_cap.click()
        self.press("HOME")
        ruler = self.window.ruler
        self.window.show()
        self.app.processEvents()
        QTest.mouseClick(ruler, Qt.LeftButton, pos=QPoint(round(ruler.x_of(2.5)), ruler.TRACK_Y))
        saved = Store(self.root).profiles["Driving"]
        self.assertEqual((saved.toggle_key, saved.full_press_mm, saved.deadzone_mm),
                         ("HOME", 2.5, 0.2))

    def test_switching_profiles(self):
        self.window.choose_profile("Forza Horizon 6")
        self.assertEqual(self.cap("B").text(), ";")
        self.assertEqual(Store(self.root).last.name, "Forza Horizon 6")


if __name__ == "__main__":
    unittest.main()
