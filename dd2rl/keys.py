"""Where each key sits in the keyboard's matrix: 6 rows of 21 slots.

The layouts follow the tables in DrunkDeer's web driver. A slot without a name
still works as an analog input, it just cannot be blocked in games.
"""

SLOT_COUNT = 126
_ROW_LENGTH = 21


class Layout:
    def __init__(self, *rows: str):
        """One string per row, names separated by spaces, "_" for an empty slot."""
        self._names = {row * _ROW_LENGTH + column: name
                       for row, text in enumerate(rows)
                       for column, name in enumerate(text.split()) if name != "_"}
        self._slots = {name: slot for slot, name in self._names.items()}

    def name_of(self, slot: int) -> str:
        return self._names.get(slot, f"#{slot}")

    def slot_of(self, name: str):
        """The key's slot, or None if this keyboard has no key by that name."""
        if name.startswith("#") and name[1:].isdigit() and int(name[1:]) < SLOT_COUNT:
            return int(name[1:])
        return self._slots.get(name)

    @property
    def names(self):
        return self._slots.keys()


G75 = Layout(
    "ESC F1 F2 F3 F4 F5 F6 F7 F8 F9 F10 F11 F12 PRTSC INS DEL",
    "` 1 2 3 4 5 6 7 8 9 0 - = BACKSPACE _ HOME",
    "TAB Q W E R T Y U I O P [ ] \\ _ PGUP",
    "CAPSLOCK A S D F G H J K L ; ' # ENTER _ PGDN",
    "LSHIFT < Z X C V B N M , . / RSHIFT UP _ END",
    "LCTRL WIN LALT _ _ _ SPACE _ _ RALT FN _ RCTRL LEFT DOWN RIGHT",
)
G75_JP = Layout(
    "ESC F1 F2 F3 F4 F5 F6 F7 F8 F9 F10 F11 F12 PRTSC INS DEL",
    "` 1 2 3 4 5 6 7 8 9 0 - = YEN BACKSPACE HOME",
    "TAB Q W E R T Y U I O P [ ] _ _ PGUP",
    "CAPSLOCK A S D F G H J K L ; ' # _ ENTER PGDN",
    "LSHIFT _ Z X C V B N M , . / RO RSHIFT UP END",
    "LCTRL WIN LALT _ _ _ SPACE _ _ RALT FN _ RCTRL LEFT DOWN RIGHT",
)
# A75 family and X60. The vendor gives no names for the right-hand column.
A75 = Layout(
    "ESC _ F1 F2 F3 F4 F5 F6 F7 F8 F9 F10 F11 F12",
    "` 1 2 3 4 5 6 7 8 9 0 - = BACKSPACE",
    "TAB Q W E R T Y U I O P [ ] \\",
    "CAPSLOCK A S D F G H J K L ; ' # ENTER",
    "LSHIFT < Z X C V B N M , . / _ RSHIFT UP",
    "LCTRL WIN LALT _ _ _ SPACE _ _ _ RALT FN APP LEFT DOWN RIGHT RCTRL",
)
G65 = Layout(
    "",
    "ESC 1 2 3 4 5 6 7 8 9 0 - = BACKSPACE DEL",
    "TAB Q W E R T Y U I O P [ ] \\ END",
    "CAPSLOCK A S D F G H J K L ; ' # ENTER PGUP",
    "LSHIFT < Z X C V B N M , . / RSHIFT UP PGDN",
    "LCTRL WIN LALT _ _ _ SPACE _ _ RALT FN _ LEFT DOWN RIGHT",
)
G60 = Layout(
    "",
    "ESC 1 2 3 4 5 6 7 8 9 0 - = BACKSPACE",
    "TAB Q W E R T Y U I O P [ ] \\",
    "CAPSLOCK A S D F G H J K L ; ' # ENTER",
    "LSHIFT < Z X C V B N M , . / _ RSHIFT",
    "LCTRL WIN LALT _ _ _ SPACE _ _ _ RALT FN _ RCTRL",
)

ALL_NAMES = frozenset().union(*(layout.names for layout in (G75, G75_JP, A75, G65, G60)))


def check_key(name: str) -> None:
    """Raise ValueError unless name is a key on some supported keyboard."""
    if name not in ALL_NAMES and G75.slot_of(name) is None:
        raise ValueError(f'"{name}" is not a key name')
