"""Start DD2RL: the window, or --keys to see what the keyboard reports."""

import argparse
import signal
import sys
import time

from .drunkdeer import Keyboard


def show_keys() -> int:
    """Print every key press with its name, slot and deepest travel."""
    try:
        keyboard = Keyboard.open()
    except (OSError, ImportError, ValueError) as error:
        print(f"Could not open the keyboard: {error}")
        return 1
    if keyboard is None:
        print("No DrunkDeer keyboard found. Plug it in.")
        return 1
    print(f"Found a {keyboard.name} (firmware {keyboard.firmware}). Press keys. Ctrl+C stops.")
    deepest = {}
    try:
        while True:
            travel = keyboard.read_travel()
            if travel is None:
                continue
            for slot, mm in enumerate(travel):
                if mm > 0.3:
                    deepest[slot] = max(mm, deepest.get(slot, 0))
                elif slot in deepest:
                    print(f"{keyboard.layout.name_of(slot):10} slot {slot:3}  deepest {deepest.pop(slot):.1f} mm")
            time.sleep(0.005)
    except KeyboardInterrupt:
        return 0
    finally:
        keyboard.close()


def backends():
    if sys.platform == "win32":
        from . import windows as system
    else:
        from . import linux as system
    return system.Gamepad, system.KeyBlocker


def main(argv=None) -> int:
    parser = argparse.ArgumentParser(prog="dd2rl", description="DrunkDeer keyboard as an Xbox controller")
    parser.add_argument("--profile", help="open with this profile")
    parser.add_argument("--keys", action="store_true", help="show what each key reports, then exit")
    args = parser.parse_args(argv)
    if args.keys:
        return show_keys()

    from PySide6.QtCore import QLockFile
    from PySide6.QtWidgets import QApplication, QMessageBox

    from .engine import Engine
    from .profile import Store
    from .ui import Window

    app = QApplication(sys.argv[:1])
    app.setApplicationName("DD2RL")
    store = Store()
    lock = QLockFile(str(store.root / "running.lock"))
    if not lock.tryLock(0):
        QMessageBox.information(None, "DD2RL", "DD2RL is already running.")
        return 1
    profile = store.profiles.get(args.profile) if args.profile else None
    profile = profile or store.last
    create_pad, create_blocker = backends()
    engine = Engine(profile, Keyboard.open, create_pad, create_blocker)
    engine.start()
    window = Window(store, engine, profile)
    window.show()
    signal.signal(signal.SIGINT, lambda *_: app.quit())
    signal.signal(signal.SIGTERM, lambda *_: app.quit())
    try:
        return app.exec()
    finally:
        engine.stop()


if __name__ == "__main__":
    sys.exit(main())
