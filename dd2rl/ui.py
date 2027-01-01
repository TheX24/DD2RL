"""The window: pick a game, click a control, press the key for it."""

from PySide6.QtCore import QPoint, Qt, QTimer
from PySide6.QtWidgets import (QComboBox, QHBoxLayout, QInputDialog, QLabel, QMenu, QMessageBox,
                               QPushButton, QVBoxLayout, QWidget)

from .mapping import build_state, depth
from .profile import INPUT_GROUPS, Profile
from .widgets import WARNING, Keycap, PadView, Switch, TravelRuler

TOGGLE = "toggle"  # capture target for the on/off key
LABELS = {input_id: (label if group == "Buttons" else f"{group.removesuffix('s')} {label.lower()}")
          for group, rows in INPUT_GROUPS for input_id, label in rows}
HINT_BIND = "Click, then press a key on the keyboard"
HINT_START = "Click a control, then press the key for it. Right-click to remove a key."

_KEY_LABELS = {"UP": "↑", "DOWN": "↓", "LEFT": "←", "RIGHT": "→", "ESC": "Esc", "SPACE": "Space",
               "TAB": "Tab", "ENTER": "Enter", "BACKSPACE": "Bksp", "CAPSLOCK": "Caps",
               "LSHIFT": "L Shift", "RSHIFT": "R Shift", "LCTRL": "L Ctrl", "RCTRL": "R Ctrl",
               "LALT": "L Alt", "RALT": "R Alt", "WIN": "Win", "PGUP": "PgUp", "PGDN": "PgDn",
               "HOME": "Home", "END": "End", "DEL": "Del", "INS": "Ins", "PRTSC": "PrtSc",
               "APP": "Menu", "FN": "Fn", "YEN": "¥", "RO": "Ro"}


def key_label(key: str) -> str:
    """How a key name is printed on a keycap."""
    return _KEY_LABELS.get(key, key)


def _button(text, on_click=None):
    button = QPushButton(text)
    # Keys pressed while binding must not click or move between buttons.
    button.setFocusPolicy(Qt.NoFocus)
    if on_click:
        button.clicked.connect(lambda *_: on_click())
    return button


class Window(QWidget):
    def __init__(self, store, engine, profile: Profile):
        super().__init__()
        self.store, self.engine, self.profile = store, engine, profile
        self.capture = None   # input id or TOGGLE while waiting for a key
        self.capture_after = 0
        self.state = engine.snapshot()
        self.pad_state = build_state(profile, self.state.travel)
        self.setWindowTitle("DD2RL")
        self.setFocusPolicy(Qt.StrongFocus)
        self._build()
        self._show_profiles()
        self._show_profile()
        self.timer = QTimer(self, interval=16, timeout=self.refresh)
        self.timer.start()
        self.refresh()

    # --- layout ---------------------------------------------------------------

    def _build(self):
        layout = QVBoxLayout(self)
        layout.setContentsMargins(20, 16, 20, 16)
        layout.setSpacing(12)

        top = QHBoxLayout()
        top.setSpacing(8)
        self.profiles = QComboBox()
        self.profiles.setFocusPolicy(Qt.NoFocus)
        self.profiles.setMinimumWidth(240)
        self.profiles.textActivated.connect(self.choose_profile)
        menu = QMenu(self)
        menu.addAction("Rename…", self.rename_profile)
        menu.addAction("Delete…", self.delete_profile)
        more = _button("⋯", lambda: menu.exec(more.mapToGlobal(QPoint(0, more.height()))))
        more.setFixedWidth(40)
        more.setToolTip("Rename or delete this game")
        top.addWidget(self.profiles)
        top.addWidget(_button("New game…", self.new_profile))
        top.addWidget(more)
        top.addStretch()
        top.addWidget(QLabel("On/off key"))
        self.toggle_cap = Keycap()
        self.toggle_cap.removable = False
        self.toggle_cap.setFixedSize(66, 31)
        self.toggle_cap.setToolTip(HINT_BIND)
        self.toggle_cap.clicked.connect(lambda: self.start_capture(TOGGLE))
        top.addWidget(self.toggle_cap)
        top.addSpacing(20)
        self.status = QLabel()
        font = self.status.font()
        font.setBold(True)
        self.status.setFont(font)
        self.status.setAlignment(Qt.AlignRight | Qt.AlignVCenter)
        self.status.setMinimumWidth(130)
        top.addWidget(self.status)
        self.power = Switch()
        self.power.clicked.connect(lambda *_: self.toggle_power())
        top.addWidget(self.power)
        layout.addLayout(top)

        self.problems = QLabel(wordWrap=True)
        self.problems.setStyleSheet(f"background: rgba({WARNING.red()}, {WARNING.green()}, "
                                    f"{WARNING.blue()}, 45); border-radius: 7px; padding: 8px 12px;")
        layout.addWidget(self.problems)

        self.pad = PadView()
        for input_id, cap in self.pad.caps.items():
            cap.clicked.connect(lambda *_, i=input_id: self.start_capture(i))
            cap.removed.connect(lambda i=input_id: self.clear_binding(i))
        layout.addWidget(self.pad, 0, Qt.AlignHCenter)

        self.hint = QLabel(HINT_START, wordWrap=True)
        self.hint.setAlignment(Qt.AlignHCenter)
        layout.addWidget(self.hint)
        self.ruler = TravelRuler()
        self.ruler.changed.connect(self.change_travel)
        layout.addWidget(self.ruler)

    # --- showing state -----------------------------------------------------------

    def _show_profiles(self):
        self.profiles.clear()
        self.profiles.addItems(sorted(self.store.profiles, key=str.lower))
        self.profiles.setCurrentText(self.profile.name)

    def _show_profile(self):
        for input_id, cap in self.pad.caps.items():
            keys = self.profile.keys_for(input_id)
            missing = [key for key in keys
                       if self.state.connected and self.state.layout.slot_of(key) is None]
            cap.show_state(", ".join(map(key_label, keys)), self.capture == input_id, bool(missing))
            tip = f"{LABELS[input_id]}: {HINT_BIND[0].lower()}{HINT_BIND[1:]}"
            if missing:
                tip = (f"{LABELS[input_id]}: DD2RL knows no {', '.join(missing)} key on this "
                       "keyboard. Click, then press another key.")
            cap.setToolTip(tip)
        self.toggle_cap.show_state(key_label(self.profile.toggle_key), self.capture == TOGGLE, False)
        self.ruler.set_values(self.profile.deadzone_mm, self.profile.full_press_mm)

    def refresh(self):
        state = self.engine.snapshot()
        changed = state.model != self.state.model
        self.state = state
        title = f"DD2RL - {state.model}" if state.model else "DD2RL"
        if title != self.windowTitle():
            self.setWindowTitle(title)
        if changed:
            self._show_profile()
        if self.capture and state.presses > self.capture_after and state.last_pressed:
            self.finish_capture(state.last_pressed)
        self._show_presses(state)

        usable = state.connected and state.has_pad
        if not state.connected:
            text = "No keyboard"
        elif not state.has_pad:
            text = "No virtual controller"
        else:
            text = "Controller on" if state.enabled else "Controller off"
        if text != self.status.text():
            self.status.setText(text)
        self.power.setEnabled(usable)
        self.power.setChecked(state.enabled)
        self.power.setToolTip("While on, the mapped keys go to the game as controller input. "
                              "While off, the keyboard types normally.")
        problems = "\n".join((*state.problems, *self.store.errors))
        self.problems.setVisible(bool(problems))
        if problems != self.problems.text():
            self.problems.setText(problems)

    def _show_presses(self, state):
        """Move the picture along with the real keys, also while the controller is off."""
        self.pad_state = build_state(self.profile, state.travel, self.pad_state,
                                     state.layout, state.limit_mm)
        deepest = 0.0
        for input_id, cap in self.pad.caps.items():
            slots = (state.layout.slot_of(key) for key in self.profile.keys_for(input_id))
            mm = max((state.travel[slot] for slot in slots if slot is not None), default=0.0)
            deepest = max(deepest, mm)
            cap.set_level(depth(mm, self.profile, state.limit_mm))
        self.pad.show_pad(self.pad_state, state.model)
        self.ruler.show_depth(round(deepest, 1), state.limit_mm)

    # --- actions --------------------------------------------------------------------

    def toggle_power(self):
        self.engine.set_enabled(not self.engine.snapshot().enabled)
        self.refresh()

    def start_capture(self, target):
        if self.capture == target:  # clicking again cancels
            self.cancel_capture()
            return
        state = self.engine.snapshot()
        if not state.connected:
            self.hint.setText("Plug in the keyboard to change keys.")
            return
        self.capture, self.capture_after = target, state.presses
        self.engine.set_capturing(True)
        self.setFocus()
        what = "turning the controller on and off" if target == TOGGLE else LABELS[target]
        self.hint.setText(f"Press the key for {what}. Click it again to cancel.")
        self._show_profile()

    def cancel_capture(self):
        self.capture = None
        self.engine.set_capturing(False)
        self.hint.setText(HINT_START)
        self._show_profile()

    def finish_capture(self, key):
        target, note = self.capture, ""
        moved_from = self.profile.bindings.get(key)
        if target == TOGGLE:
            self.profile.set_toggle_key(key)
            if moved_from:
                note = f"{key_label(key)} no longer controls {LABELS[moved_from]}."
        else:
            was_toggle = key == self.profile.toggle_key
            self.profile.bind(target, key)
            if was_toggle:
                note = f"The on/off key is now {key_label(self.profile.toggle_key)}."
            elif moved_from and moved_from != target:
                note = f"{key_label(key)} moved from {LABELS[moved_from]}."
        if key.startswith("#"):
            note = f"{note} DD2RL does not know what {key} types, so games still see it.".strip()
        self.cancel_capture()
        if note:
            self.hint.setText(note)
        self._changed()

    def clear_binding(self, input_id):
        self.cancel_capture()
        self.profile.unbind(input_id)
        self._changed()

    def change_travel(self, deadzone, full_press):
        self.profile = Profile(**{**vars(self.profile), "deadzone_mm": deadzone,
                                  "full_press_mm": full_press})
        self._changed()

    def _changed(self):
        try:
            self.store.save(self.profile)
        except OSError as error:
            self.hint.setText(f"Could not save: {error}")
        self.engine.set_profile(self.profile)
        self._show_profile()

    def choose_profile(self, name):
        self.profile = self.store.profiles[name]
        self.store.remember(name)
        self.engine.set_profile(self.profile)
        self.cancel_capture()
        self._show_profiles()

    def _ask_name(self, title, start=""):
        name, accepted = QInputDialog.getText(self, title, "Name of the game", text=start)
        name = name.strip()
        if not accepted or not name or name == start:
            return None
        if name in self.store.profiles:
            QMessageBox.information(self, title, f'There is already a game called "{name}".')
            return None
        return name

    def new_profile(self):
        """Start from the profile on screen: most games differ by a few keys."""
        name = self._ask_name("New game")
        if name:
            self.store.save(self.profile.copy(name))
            self.choose_profile(name)

    def rename_profile(self):
        old = self.profile.name
        name = self._ask_name("Rename game", old)
        if name:
            self.store.save(self.profile.copy(name))
            self.store.delete(old)
            self.choose_profile(name)

    def delete_profile(self):
        answer = QMessageBox.question(self, "Delete game",
                                      f'Delete "{self.profile.name}"? This cannot be undone.')
        if answer == QMessageBox.Yes:
            self.store.delete(self.profile.name)
            self.choose_profile(self.store.last.name)
