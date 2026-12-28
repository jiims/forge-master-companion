"""The pieces that the pages are made of."""

from __future__ import annotations

from typing import Callable, Iterable, Sequence

from PySide6.QtCore import QEvent, QModelIndex, QObject, QPoint, QRect, QSize, Qt
from PySide6.QtGui import QColor, QFontMetrics, QPainter
from PySide6.QtWidgets import (
    QApplication,
    QAbstractItemView,
    QAbstractSpinBox,
    QButtonGroup,
    QCheckBox,
    QComboBox,
    QFrame,
    QHBoxLayout,
    QHeaderView,
    QLabel,
    QLayout,
    QLayoutItem,
    QPushButton,
    QScrollArea,
    QSizePolicy,
    QStyledItemDelegate,
    QStyle,
    QStyleOptionViewItem,
    QTableWidget,
    QVBoxLayout,
    QWidget,
)

from forge_master.ui import theme

ROW_HEIGHT = 36


class Ground(QWidget):
    """What everything is on. It draws itself, because a style sheet of its own would go for all of that."""

    def paintEvent(self, event) -> None:
        QPainter(self).fillRect(event.rect(), QColor(theme.look().ground))


def label(role: str = "", wrap: bool = False) -> QLabel:
    """role: one of those that theme.py styles, such as "title", "heading", "muted" or "warning"."""
    made = QLabel()
    made.setWordWrap(wrap)
    if role:
        made.setProperty("role", role)
    return made


def button(role: str = "") -> QPushButton:
    made = QPushButton()
    made.setCursor(Qt.CursorShape.PointingHandCursor)
    if role:
        made.setProperty("role", role)
    return made


def give_role(widget: QWidget, role: str) -> None:
    """Another role for one that has been drawn already."""
    if widget.property("role") != role:
        widget.setProperty("role", role)
        widget.style().unpolish(widget)
        widget.style().polish(widget)


def chip(role: str = "chip") -> QPushButton:
    """A button that stays pressed."""
    made = button(role)
    made.setCheckable(True)
    return made


def card(role: str = "card", margin: int = 22, spacing: int = 14) -> tuple[QFrame, QVBoxLayout]:
    made = QFrame()
    made.setProperty("role", role)
    layout = QVBoxLayout(made)
    layout.setContentsMargins(margin, margin - 2, margin, margin - 2)
    layout.setSpacing(spacing)
    return made, layout


def row(*widgets: QWidget | None, spacing: int = 10) -> QHBoxLayout:
    """Side by side; None is where the free space goes."""
    made = QHBoxLayout()
    made.setSpacing(spacing)
    for widget in widgets:
        if widget is None:
            made.addStretch(1)
        else:
            made.addWidget(widget)
    return made


def segment(buttons: Iterable[QPushButton], owner: QWidget) -> tuple[QFrame, QButtonGroup]:
    """Buttons of which one is pressed, in a frame of their own."""
    frame, group = QFrame(), QButtonGroup(owner)
    frame.setProperty("role", "segment")
    frame.setSizePolicy(QSizePolicy.Policy.Maximum, QSizePolicy.Policy.Fixed)
    layout = QHBoxLayout(frame)
    layout.setContentsMargins(4, 4, 4, 4)
    layout.setSpacing(4)
    for made in buttons:
        made.setCheckable(True)
        group.addButton(made)
        layout.addWidget(made)
    return frame, group


class Column(QWidget):
    """To be scrolled: as high as what it holds is at its width, and not at the least width it could have."""

    def minimumSizeHint(self) -> QSize:
        return QSize(super().minimumSizeHint().width(), 0)

    def event(self, event: QEvent) -> bool:
        done = super().event(event)
        area = self.parentWidget() and self.parentWidget().parentWidget()
        if event.type() == QEvent.Type.LayoutRequest and isinstance(area, QScrollArea):
            QApplication.postEvent(area, QEvent(QEvent.Type.LayoutRequest))  # what it holds is higher or lower now
        return done


def scrolled(content: QWidget) -> QScrollArea:
    area = QScrollArea()
    content.setObjectName("scrolled")
    area.setWidgetResizable(True)
    area.setFrameShape(QFrame.Shape.NoFrame)
    area.setHorizontalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAlwaysOff)
    area.setWidget(content)
    return area


def table(
    columns: int, wide: Sequence[int] = (), selectable: bool = False, row_height: int = ROW_HEIGHT
) -> QTableWidget:
    """A read-only table. The wide columns share what the others leave; without any, all do."""
    made = QTableWidget(0, columns)
    made.setEditTriggers(QAbstractItemView.EditTrigger.NoEditTriggers)
    made.setSelectionBehavior(QAbstractItemView.SelectionBehavior.SelectRows)
    made.setSelectionMode(
        QAbstractItemView.SelectionMode.SingleSelection
        if selectable
        else QAbstractItemView.SelectionMode.NoSelection
    )
    made.setFocusPolicy(Qt.FocusPolicy.NoFocus)
    made.setShowGrid(False)
    made.verticalHeader().setVisible(False)
    theme.make_room(made, rows=row_height)
    header = made.horizontalHeader()
    header.setDefaultAlignment(Qt.AlignmentFlag.AlignLeft | Qt.AlignmentFlag.AlignVCenter)
    header.setHighlightSections(False)
    for column in range(columns):
        stretch = not wide or column in wide
        header.setSectionResizeMode(
            column,
            QHeaderView.ResizeMode.Stretch if stretch else QHeaderView.ResizeMode.ResizeToContents,
        )
    return made


class WrappedText(QStyledItemDelegate):
    """Text over as many lines as it needs. Qt forgets the padding of the cell when it counts them."""

    PADDING = QSize(28, 12)

    def __init__(self, view: QTableWidget) -> None:
        super().__init__(view)
        self._view = view

    def sizeHint(self, option: QStyleOptionViewItem, index: QModelIndex) -> QSize:
        width = self._view.columnWidth(index.column()) - self.PADDING.width()
        text = QFontMetrics(self._view.font()).boundingRect(
            QRect(0, 0, max(width, 1), 10_000), Qt.TextFlag.TextWordWrap, index.data() or ""
        )
        return QSize(self._view.columnWidth(index.column()), text.height() + self.PADDING.height())


class Switch(QCheckBox):
    """A check box that looks like a switch, with its text after it."""

    TRACK, KNOB, GAP = QSize(42, 24), 18, 10

    def sizeHint(self) -> QSize:
        text = QFontMetrics(self.font()).horizontalAdvance(self.text())
        return QSize(self.TRACK.width() + (self.GAP + text + 4 if text else 0), self.TRACK.height() + 4)

    minimumSizeHint = sizeHint

    def hitButton(self, position: QPoint) -> bool:
        return self.rect().contains(position)

    def paintEvent(self, event) -> None:
        look, painter = theme.look(), QPainter(self)
        painter.setRenderHint(QPainter.RenderHint.Antialiasing)
        painter.setOpacity(1.0 if self.isEnabled() else 0.45)
        top, on = (self.height() - self.TRACK.height()) // 2, self.isChecked()
        painter.setPen(QColor(look.text) if self.hasFocus() else Qt.PenStyle.NoPen)
        painter.setBrush(QColor(look.good if on else look.faint))
        track = QRect(QPoint(0, top), self.TRACK).adjusted(0, 0, -1, -1)
        painter.drawRoundedRect(track, 12, 12)
        painter.setPen(Qt.PenStyle.NoPen)
        painter.setBrush(QColor(theme.INK if on and look.dark else "#ffffff"))
        painter.drawEllipse(self.TRACK.width() - self.KNOB - 3 if on else 3, top + 3, self.KNOB, self.KNOB)
        if self.text():
            painter.setPen(QColor(look.text))
            left = self.TRACK.width() + self.GAP
            painter.drawText(
                QRect(left, 0, self.width() - left, self.height()),
                Qt.AlignmentFlag.AlignVCenter | Qt.AlignmentFlag.AlignLeft, self.text(),
            )
        painter.end()


class Bar(QWidget):
    """How much of 100 percent."""

    def __init__(self) -> None:
        super().__init__()
        self.setFixedHeight(8)
        self._share, self._color = 0.0, ""

    def show_share(self, percent: float, color: str) -> None:
        self._share, self._color = max(0.0, min(1.0, percent / 100)), color
        self.update()

    def paintEvent(self, event) -> None:
        painter = QPainter(self)
        painter.setRenderHint(QPainter.RenderHint.Antialiasing)
        painter.setPen(Qt.PenStyle.NoPen)
        painter.setBrush(QColor(theme.look().field))
        painter.drawRoundedRect(self.rect(), 4, 4)
        if self._share:
            painter.setBrush(QColor(self._color))
            painter.drawRoundedRect(0, 0, max(8, round(self.width() * self._share)), 8, 4, 4)
        painter.end()


class NavDelegate(QStyledItemDelegate):
    """An entry of the menu: an icon on a rounded square in the colour of its page, and a name."""

    HEIGHT, ICON = 45, 34

    def __init__(self, pages: Sequence[str], owner: QWidget) -> None:
        super().__init__(owner)
        self._pages = pages

    def sizeHint(self, option, index) -> QSize:
        return QSize(100, max(self.HEIGHT, theme.px(34)))

    def paint(self, painter: QPainter, option, index) -> None:
        look, page = theme.look(), self._pages[index.row()]
        accent, tint = look.accents[page]
        chosen = bool(option.state & QStyle.StateFlag.State_Selected)
        painter.save()
        painter.setRenderHint(QPainter.RenderHint.Antialiasing)
        painter.setPen(Qt.PenStyle.NoPen)
        place = option.rect.adjusted(0, 1, 0, -1)
        over = bool(option.state & QStyle.StateFlag.State_MouseOver)
        if chosen or over:
            ground = (look.text if look.dark else tint) if chosen else look.field
            painter.setBrush(QColor(ground))
            painter.drawRoundedRect(place, 13, 13)
        square = QRect(place.left() + 8, place.center().y() - self.ICON // 2 + 1, self.ICON, self.ICON)
        if look.dark:
            square_color, icon, words = tint, accent, look.muted
            if chosen:
                square_color, icon, words = theme.INK, accent, theme.INK
        else:
            square_color, icon, words = (accent, "#ffffff", accent) if chosen else (tint, accent, "#3B4256")
        painter.setBrush(QColor(square_color))
        painter.drawRoundedRect(square, 10, 10)
        painter.drawPixmap(square.left() + 7, square.top() + 7, theme.pixmap(page, icon))
        font = option.font
        font.setWeight(font.Weight.DemiBold)
        painter.setFont(font)
        painter.setPen(QColor(words))
        painter.drawText(
            place.adjusted(self.ICON + 20, 0, -6, 0),
            Qt.AlignmentFlag.AlignVCenter | Qt.AlignmentFlag.AlignLeft, index.data(),
        )
        painter.restore()


class FlowLayout(QLayout):
    """Left to right, and on to the next line when there is no more room."""

    def __init__(self, spacing: int = 9) -> None:
        super().__init__()
        self._items: list[QLayoutItem] = []
        self.setContentsMargins(0, 0, 0, 0)
        self.setSpacing(spacing)

    def addItem(self, item: QLayoutItem) -> None:
        self._items.append(item)

    def count(self) -> int:
        return len(self._items)

    def itemAt(self, index: int) -> QLayoutItem | None:
        return self._items[index] if 0 <= index < len(self._items) else None

    def takeAt(self, index: int) -> QLayoutItem | None:
        return self._items.pop(index) if 0 <= index < len(self._items) else None

    def expandingDirections(self) -> Qt.Orientation:
        return Qt.Orientation(0)

    def hasHeightForWidth(self) -> bool:
        return True

    def heightForWidth(self, width: int) -> int:
        return self._arrange(QRect(0, 0, width, 0), move=False)

    def setGeometry(self, place: QRect) -> None:
        super().setGeometry(place)
        self._arrange(place, move=True)

    def sizeHint(self) -> QSize:
        return self.minimumSize()

    def minimumSize(self) -> QSize:
        size = QSize()
        for item in self._items:
            size = size.expandedTo(item.minimumSize())
        return size

    def _arrange(self, place: QRect, move: bool) -> int:
        x, y, line = place.x(), place.y(), 0
        for item in self._items:
            if item.widget() is not None and item.widget().isHidden():
                continue
            size = item.sizeHint()
            if x > place.x() and x + size.width() > place.right() + 1:
                x, y, line = place.x(), y + line + self.spacing(), 0
            if move:
                item.setGeometry(QRect(QPoint(x, y), size))
            x += size.width() + self.spacing()
            line = max(line, size.height())
        return y + line - place.y()


class TileLayout(FlowLayout):
    """Tiles in columns, as many as fit and at most ``most``."""

    def __init__(self, most: int, spacing: int = 9) -> None:
        super().__init__(spacing)
        self._most = most

    def _arrange(self, place: QRect, move: bool) -> int:
        items = [item for item in self._items if not (item.widget() and item.widget().isHidden())]
        if not items:
            return 0
        sizes, gap = [item.sizeHint() for item in items], self.spacing()
        for count in range(self._most, 0, -1):
            widths = [max((size.width() for size in sizes[i::count]), default=0) for i in range(count)]
            room = place.width() - gap * (count - 1)
            if sum(widths) <= room:
                break
        if max(widths) <= room // count:
            widths = [room // count] * count
        else:
            widths = [width + max(0, room - sum(widths)) // count for width in widths]
        height = max(size.height() for size in sizes)
        if move:
            for index, item in enumerate(items):
                line, column = divmod(index, count)
                left = place.x() + sum(widths[:column]) + gap * column
                item.setGeometry(QRect(left, place.y() + line * (height + gap), widths[column], height))
        lines = (len(items) + count - 1) // count
        return lines * height + (lines - 1) * gap


def flow(widgets: Iterable[QWidget], spacing: int = 9, layout: FlowLayout | None = None) -> QWidget:
    holder = QWidget()
    layout = layout or FlowLayout(spacing)
    holder.setLayout(layout)
    for widget in widgets:
        layout.addWidget(widget)
    policy = QSizePolicy(QSizePolicy.Policy.Preferred, QSizePolicy.Policy.Minimum)
    policy.setHeightForWidth(True)
    holder.setSizePolicy(policy)
    return holder


class _WheelNeedsFocus(QObject):
    """A number or a choice under the mouse is not changed by scrolling past it."""

    def eventFilter(self, watched: QObject, event: QEvent) -> bool:
        kind = event.type()
        if kind not in (QEvent.Type.Polish, QEvent.Type.Wheel):
            return False
        if not isinstance(watched, (QAbstractSpinBox, QComboBox)):
            return False
        if kind == QEvent.Type.Polish:
            if watched.focusPolicy() == Qt.FocusPolicy.WheelFocus:
                watched.setFocusPolicy(Qt.FocusPolicy.StrongFocus)  # or the wheel would give it the focus
            return False
        if watched.hasFocus():
            return False
        event.ignore()  # on to the page, which scrolls
        return True


def wheel_needs_focus() -> None:
    """For every spin box and combo box of the app, also those made later."""
    application = QApplication.instance()
    if application.findChild(_WheelNeedsFocus) is None:
        application.installEventFilter(_WheelNeedsFocus(application))


def clear(layout: QLayout) -> None:
    while (item := layout.takeAt(0)) is not None:
        if item.widget() is not None:
            # Hidden at once: until it is deleted it would still be drawn, over its replacement.
            item.widget().hide()
            item.widget().deleteLater()


Message = Callable[[], str]
"""A function rather than a text, so that it is always the current one."""
