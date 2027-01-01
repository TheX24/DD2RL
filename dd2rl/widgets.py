"""The drawn parts of the window: keycaps, the controller, the switch and the travel ruler.

Colours come from the desktop theme, so the window follows light, dark and accent.
"""

from PySide6.QtCore import QPointF, QRectF, QSize, Qt, Signal
from PySide6.QtGui import QColor, QFont, QPainter, QPainterPath, QPalette, QPen
from PySide6.QtWidgets import QAbstractButton, QWidget

from .mapping import PadState

WARNING = QColor("#e5a14b")


def mix(a: QColor, b: QColor, amount: float) -> QColor:
    return QColor.fromRgbF(*(x + (y - x) * amount for x, y in
                             zip((a.redF(), a.greenF(), a.blueF()), (b.redF(), b.greenF(), b.blueF()))))


class Colors:
    def __init__(self, palette: QPalette):
        self.back = palette.color(QPalette.Window)
        self.text = palette.color(QPalette.WindowText)
        self.accent = palette.color(QPalette.Highlight)
        self.on_accent = palette.color(QPalette.HighlightedText)
        self.body = mix(self.back, self.text, 0.06)
        self.edge = mix(self.back, self.text, 0.16)
        self.part = mix(self.back, self.text, 0.11)
        self.cap = mix(self.back, self.text, 0.17)
        self.base = mix(self.back, self.text, 0.30)
        self.muted = mix(self.back, self.text, 0.58)


def _painter(widget) -> QPainter:
    painter = QPainter(widget)
    painter.setRenderHint(QPainter.Antialiasing)
    return painter


def _font(painter: QPainter, size: float, bold: bool = False) -> None:
    font = QFont(painter.font())
    font.setPixelSize(round(size))
    font.setWeight(QFont.DemiBold if bold else QFont.Normal)
    painter.setFont(font)


class Keycap(QAbstractButton):
    """A key bound to one control. It sinks and fills as far as the key is pressed."""

    removed = Signal()

    def __init__(self, parent=None, round_shape: bool = False):
        super().__init__(parent)
        self.round = round_shape
        self.level = 0.0
        self.waiting = False
        self.warning = False
        self.removable = True
        self.setFocusPolicy(Qt.NoFocus)  # the keys being bound must not click things
        self.setCursor(Qt.PointingHandCursor)
        self.setAttribute(Qt.WA_Hover)

    def show_state(self, text: str, waiting: bool, warning: bool) -> None:
        if (text, waiting, warning) != (self.text(), self.waiting, self.warning):
            self.setText(text)
            self.waiting, self.warning = waiting, warning
            self.update()

    def set_level(self, level: float) -> None:
        if abs(level - self.level) > 0.004:
            self.level = level
            self.update()

    def _cross(self) -> QRectF:
        return QRectF(self.width() - 15, 0, 15, 15)

    def mousePressEvent(self, event):
        on_cross = (self.removable and self.text() and not self.round
                    and self._cross().contains(event.position()))
        if event.button() == Qt.RightButton or (event.button() == Qt.LeftButton and on_cross):
            if self.removable and self.text():
                self.removed.emit()
            return
        super().mousePressEvent(event)

    def paintEvent(self, _):
        c, p = Colors(self.palette()), _painter(self)
        empty = not self.text() and not self.waiting
        area = QRectF(1, 1, self.width() - 2, self.height() - 2)
        radius = area.height() / 2 if self.round else 7
        sink = 0 if empty else 3 * self.level
        face = area.adjusted(0, sink, 0, -3 + sink)
        shape = QPainterPath()
        shape.addRoundedRect(face, radius, radius)

        if empty:
            p.setPen(QPen(c.accent if self.underMouse() else c.base, 1.2, Qt.DashLine))
            p.setBrush(c.body)
            p.drawPath(shape)
        else:
            p.setPen(Qt.NoPen)
            p.setBrush(c.base)
            p.drawRoundedRect(area.adjusted(0, 3, 0, 0), radius, radius)
            p.setBrush(mix(c.cap, c.text, 0.07) if self.underMouse() else c.cap)
            p.drawPath(shape)
            if self.level > 0:  # the fill rises with key travel
                p.save()
                p.setClipPath(shape)
                p.fillRect(face.adjusted(0, face.height() * (1 - self.level), 0, 0), c.accent)
                p.restore()
        if self.waiting or self.warning:
            p.setPen(QPen(c.accent if self.waiting else WARNING, 2))
            p.setBrush(Qt.NoBrush)
            p.drawPath(shape)

        if self.waiting:
            text, color = "…", c.accent
        elif empty:
            text, color = "+", c.muted
        else:
            text, color = self.text(), c.on_accent if self.level > 0.5 else c.text
        _font(p, 13, bold=True)
        if p.fontMetrics().horizontalAdvance(text) > face.width() - 8:
            _font(p, 10, bold=True)
        p.setPen(color)
        p.drawText(face, Qt.AlignCenter, text)

        if self.removable and not empty and not self.round and self.underMouse():
            cross = self._cross()
            p.setPen(Qt.NoPen)
            p.setBrush(c.text)
            p.drawEllipse(cross.adjusted(1, 1, -1, -1))
            p.setPen(QPen(c.back, 1.4))
            inner = cross.adjusted(5, 5, -5, -5)
            p.drawLine(inner.topLeft(), inner.bottomRight())
            p.drawLine(inner.topRight(), inner.bottomLeft())


# --- the controller -----------------------------------------------------------

LEFT_STICK, RIGHT_STICK = QPointF(220, 190), QPointF(555, 318)
DPAD, FACE = QPointF(325, 318), QPointF(660, 190)
TRIGGERS = {"lt": QRectF(196, 10, 92, 48), "rt": QRectF(592, 10, 92, 48)}
BUMPERS = {"LB": QRectF(178, 68, 144, 24), "RB": QRectF(558, 68, 144, 24)}
FACE_BUTTONS = {"Y": QPointF(660, 156), "A": QPointF(660, 224),
                "X": QPointF(626, 190), "B": QPointF(694, 190)}
PILLS = {"BACK": (QRectF(372, 178, 36, 18), "View"), "START": (QRectF(472, 178, 36, 18), "Menu")}


def _around(center: QPointF, x: float, y: float, prefix: str) -> dict:
    """Caps for the four directions of a stick: (centre x, centre y, width, height)."""
    return {f"{prefix}_UP": (center.x(), center.y() - y, 58, 31),
            f"{prefix}_DOWN": (center.x(), center.y() + y, 58, 31),
            f"{prefix}_LEFT": (center.x() - x, center.y(), 58, 31),
            f"{prefix}_RIGHT": (center.x() + x, center.y(), 58, 31)}


CAPS = {
    "LT": (148, 34, 66, 33), "RT": (732, 34, 66, 33),
    "LB": (132, 82, 66, 31), "RB": (748, 82, 66, 31),
    **_around(LEFT_STICK, 80, 63, "LS"), **_around(RIGHT_STICK, 76, 59, "RS"),
    "L3": (220, 190, 54, 54), "R3": (555, 318, 50, 50),
    "DPAD_UP": (325, 275, 44, 43), "DPAD_DOWN": (325, 361, 44, 43),
    "DPAD_LEFT": (280, 318, 45, 42), "DPAD_RIGHT": (370, 318, 45, 42),
    "Y": (660, 119, 58, 31), "A": (660, 261, 58, 31),
    "X": (576, 190, 58, 31), "B": (744, 190, 58, 31),
    "BACK": (390, 228, 58, 31), "START": (490, 228, 58, 31),
}


class PadView(QWidget):
    """An Xbox controller with a keycap on every control."""

    def __init__(self, parent=None):
        super().__init__(parent)
        self.setFixedSize(880, 466)
        self.setMouseTracking(True)
        self.state = PadState()
        self.model = ""
        self.caps = {}
        for input_id, (x, y, width, height) in CAPS.items():
            cap = Keycap(self, round_shape=input_id in ("L3", "R3"))
            # Round caps are stick caps; they move with the stick.
            cap.setGeometry(round(x - width / 2), round(y - height / 2), width, height)
            self.caps[input_id] = cap

    @staticmethod
    def control_at(point: QPointF):
        """The control drawn under a point, so the picture is clickable and not only the caps."""
        def near(center, radius):
            return (point.x() - center.x()) ** 2 + (point.y() - center.y()) ** 2 <= radius ** 2

        for side, rect in TRIGGERS.items():
            if rect.contains(point):
                return side.upper()
        for name, rect in BUMPERS.items():
            if rect.contains(point):
                return name
        for name, center in FACE_BUTTONS.items():
            if near(center, 17):
                return name
        for name, (rect, _) in PILLS.items():
            if rect.adjusted(-4, -6, 4, 6).contains(point):
                return name
        if near(LEFT_STICK, 42):
            return "L3"
        return "R3" if near(RIGHT_STICK, 40) else None

    def mousePressEvent(self, event):
        input_id = self.control_at(event.position())
        if input_id is None:
            return
        cap = self.caps[input_id]
        if event.button() == Qt.LeftButton:
            cap.click()
        elif event.button() == Qt.RightButton and cap.text():
            cap.removed.emit()

    def mouseMoveEvent(self, event):
        if self.control_at(event.position()):
            self.setCursor(Qt.PointingHandCursor)
        else:
            self.unsetCursor()

    def show_pad(self, state: PadState, model: str) -> None:
        if (state, model) == (self.state, self.model):
            return
        self.state, self.model = state, model
        for input_id, x, y in (("L3", state.lx, state.ly), ("R3", state.rx, state.ry)):
            cx, cy, width, height = CAPS[input_id]
            self.caps[input_id].move(round(cx - width / 2 + 11 * x), round(cy - height / 2 - 11 * y))
        self.update()

    def paintEvent(self, _):
        c, p = Colors(self.palette()), _painter(self)
        state = self.state

        for side, rect in TRIGGERS.items():
            shape = QPainterPath()
            shape.addRoundedRect(rect, 22, 22)
            p.fillPath(shape, c.part)
            p.save()
            p.setClipPath(shape)
            value = getattr(state, side)
            p.fillRect(rect.adjusted(0, rect.height() * (1 - value), 0, 0), c.accent)
            p.restore()
            _font(p, 14, bold=True)
            p.setPen(c.on_accent if value > 0.5 else c.muted)
            p.drawText(rect, Qt.AlignCenter, side.upper())
        for name, rect in BUMPERS.items():
            down = name in state.buttons
            p.setPen(Qt.NoPen)
            p.setBrush(c.accent if down else c.part)
            p.drawRoundedRect(rect, 12, 12)
            _font(p, 12, bold=True)
            p.setPen(c.on_accent if down else c.muted)
            p.drawText(rect, Qt.AlignCenter, name)

        body = QPainterPath(QPointF(250, 98))
        body.lineTo(630, 98)
        body.cubicTo(745, 98, 790, 122, 808, 180)
        body.cubicTo(840, 272, 868, 372, 852, 424)
        body.cubicTo(836, 470, 784, 470, 748, 442)
        body.cubicTo(710, 412, 686, 404, 630, 404)
        body.lineTo(250, 404)
        body.cubicTo(194, 404, 170, 412, 132, 442)
        body.cubicTo(96, 470, 44, 470, 28, 424)
        body.cubicTo(12, 372, 40, 272, 72, 180)
        body.cubicTo(90, 122, 135, 98, 250, 98)
        p.setPen(QPen(c.edge, 1.5))
        p.setBrush(c.body)
        p.drawPath(body)

        p.setPen(Qt.NoPen)
        p.setBrush(c.part)
        p.drawEllipse(LEFT_STICK, 42, 42)
        p.drawEllipse(RIGHT_STICK, 40, 40)
        p.drawRect(QRectF(DPAD.x() - 23, DPAD.y() - 22, 46, 44))

        _font(p, 15, bold=True)
        for name, center in FACE_BUTTONS.items():
            down = name in state.buttons
            p.setPen(Qt.NoPen)
            p.setBrush(c.accent if down else c.part)
            p.drawEllipse(center, 17, 17)
            p.setPen(c.on_accent if down else c.text)
            p.drawText(QRectF(center.x() - 17, center.y() - 17, 34, 34), Qt.AlignCenter, name)

        _font(p, 11)
        for name, (rect, label) in PILLS.items():
            p.setPen(Qt.NoPen)
            p.setBrush(c.accent if name in state.buttons else c.part)
            p.drawRoundedRect(rect, 9, 9)
            p.setPen(c.muted)
            p.drawText(rect.translated(0, -19).adjusted(-10, 0, 10, 0), Qt.AlignCenter, label)

        _font(p, 13, bold=True)
        p.setPen(c.muted)
        p.drawText(QRectF(340, 116, 200, 22), Qt.AlignCenter, self.model or "No keyboard")


class Switch(QAbstractButton):
    def __init__(self, parent=None):
        super().__init__(parent)
        self.setCheckable(True)
        self.setFocusPolicy(Qt.NoFocus)
        self.setCursor(Qt.PointingHandCursor)
        self.setFixedSize(52, 28)

    def sizeHint(self):
        return QSize(52, 28)

    def paintEvent(self, _):
        c, p = Colors(self.palette()), _painter(self)
        p.setOpacity(1.0 if self.isEnabled() else 0.4)
        p.setPen(Qt.NoPen)
        p.setBrush(c.accent if self.isChecked() else c.base)
        p.drawRoundedRect(QRectF(self.rect()), 14, 14)
        p.setBrush(c.on_accent if self.isChecked() else c.text)
        p.drawEllipse(QPointF(38 if self.isChecked() else 14, 14), 10, 10)


class TravelRuler(QWidget):
    """Key travel in millimetres, with a handle for each of the two limits."""

    changed = Signal(float, float)  # deadzone, full press

    LEFT, RIGHT, TRACK_Y = 14, 14, 34

    def __init__(self, parent=None):
        super().__init__(parent)
        self.deadzone, self.full, self.limit, self.depth = 0.2, 3.2, 4.0, 0.0
        self._drag = None
        self.setFixedHeight(68)
        self.setCursor(Qt.PointingHandCursor)
        self.setToolTip("Drag the handles. Presses left of the first one do nothing.\n"
                        "The second one is 100%: move it left for more sensitive keys.")

    def set_values(self, deadzone: float, full: float) -> None:
        self.deadzone, self.full = deadzone, full
        self.update()

    def show_depth(self, mm: float, limit: float) -> None:
        if (mm, limit) != (self.depth, self.limit):
            self.depth, self.limit = mm, limit
            self.update()

    def x_of(self, mm: float) -> float:
        return self.LEFT + (self.width() - self.LEFT - self.RIGHT) * min(mm, self.limit) / self.limit

    def mm_at(self, x: float) -> float:
        share = (x - self.LEFT) / (self.width() - self.LEFT - self.RIGHT)
        return round(min(max(share, 0.0), 1.0) * self.limit, 1)

    def _move(self, mm: float) -> None:
        deadzone, full = self.deadzone, self.full
        if self._drag == "deadzone":
            deadzone = min(mm, 2.0, round(full - 0.5, 1))
        else:
            full = max(mm, round(deadzone + 0.5, 1))
        if (deadzone, full) != (self.deadzone, self.full):
            self.set_values(deadzone, full)
            self.changed.emit(deadzone, full)

    def mousePressEvent(self, event):
        x = event.position().x()
        shown_full = min(self.full, self.limit)
        nearer_first = abs(x - self.x_of(self.deadzone)) <= abs(x - self.x_of(shown_full))
        self._drag = "deadzone" if nearer_first else "full"
        self._move(self.mm_at(x))

    def mouseMoveEvent(self, event):
        if self._drag:
            self._move(self.mm_at(event.position().x()))

    def mouseReleaseEvent(self, event):
        self._drag = None

    def paintEvent(self, _):
        c, p = Colors(self.palette()), _painter(self)
        y, start, end = self.TRACK_Y, self.x_of(0), self.x_of(self.limit)
        low, high = self.x_of(self.deadzone), self.x_of(self.full)

        p.setPen(Qt.NoPen)
        p.setBrush(c.part)
        p.drawRoundedRect(QRectF(start, y - 5, end - start, 10), 5, 5)
        p.setBrush(mix(c.part, c.accent, 0.35))
        p.drawRect(QRectF(low, y - 5, high - low, 10))
        if self.depth > 0.05:  # the deepest mapped key right now
            p.setBrush(c.accent)
            p.drawRoundedRect(QRectF(start, y - 3, self.x_of(self.depth) - start, 6), 3, 3)

        _font(p, 11)
        for step in range(int(self.limit * 2) + 1):
            x = self.x_of(step / 2)
            p.setPen(QPen(c.base, 1))
            p.drawLine(QPointF(x, y + 9), QPointF(x, y + (15 if step % 2 == 0 else 12)))
            if step % 2 == 0:
                p.setPen(c.muted)
                label = f"{step // 2} mm" if step else "0"
                p.drawText(QRectF(x - 24, y + 17, 48, 14), Qt.AlignCenter, label)

        _font(p, 12, bold=True)
        for x, text in ((low, f"Ignore below {self.deadzone:.1f}"), (high, f"Full press {self.full:.1f}")):
            p.setPen(Qt.NoPen)
            p.setBrush(c.text)
            p.drawRoundedRect(QRectF(x - 3, y - 11, 6, 22), 3, 3)
            width = p.fontMetrics().horizontalAdvance(text) + 2
            left = min(max(x - width / 2, 0), self.width() - width)
            p.setPen(c.text)
            p.drawText(QRectF(left, 0, width, 18), Qt.AlignCenter, text)
