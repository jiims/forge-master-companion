"""A line over time."""

from __future__ import annotations

from datetime import datetime
from typing import Callable, Sequence

from PySide6.QtCore import QPointF, QRectF, Qt
from PySide6.QtGui import QColor, QPainter, QPen, QPolygonF
from PySide6.QtWidgets import QToolTip, QWidget

from forge_master.ui import theme

ROOM_BELOW, ROOM_ABOVE, ROOM_BESIDE = 24, 10, 8
LABEL_GAP = 8


class LineChart(QWidget):
    def __init__(self, written: Callable[[float], str]) -> None:
        super().__init__()
        self._written = written
        self._points: list[tuple[float, float]] = []
        self._color = ""
        self.setMinimumHeight(130)
        self.setMouseTracking(True)

    def show_points(self, points: Sequence[tuple[float, float]], color: str) -> None:
        self._points, self._color = list(points), color
        self.update()

    def _place(self) -> tuple[QRectF, Callable[[float, float], QPointF], float, float]:
        times, values = zip(*self._points)
        low, high = min(values), max(values)
        # Room around a line that hardly moves, so that a small step does not look like a cliff.
        room = max((high - low) * 0.08, abs(high) * 0.01, 0.5 if high < 1e4 else 0.0)
        low, high = low - room, high + room
        widest = max(self.fontMetrics().horizontalAdvance(self._written(v)) for v in (min(values), max(values)))
        area = QRectF(self.rect()).adjusted(widest + LABEL_GAP, ROOM_ABOVE, -ROOM_BESIDE, -theme.px(ROOM_BELOW))
        start, span = times[0], max(times[-1] - times[0], 1.0)

        def spot(when: float, value: float) -> QPointF:
            return QPointF(
                area.left() + (when - start) / span * area.width(),
                area.bottom() - (value - low) / (high - low) * area.height(),
            )

        return area, spot, min(values), max(values)

    def paintEvent(self, event) -> None:
        if len(self._points) < 2:
            return
        look, painter = theme.look(), QPainter(self)
        painter.setRenderHint(QPainter.RenderHint.Antialiasing)
        area, spot, low, high = self._place()
        for value in dict.fromkeys((low, high)):
            y = spot(self._points[0][0], value).y()
            painter.setPen(QPen(QColor(look.field), 1))
            painter.drawLine(QPointF(area.left(), y), QPointF(area.right(), y))
            painter.setPen(QColor(look.muted))
            painter.drawText(
                QRectF(0, y - theme.px(10), area.left() - LABEL_GAP, theme.px(20)),
                Qt.AlignmentFlag.AlignRight | Qt.AlignmentFlag.AlignVCenter, self._written(value),
            )
        for when, side in ((self._points[0][0], Qt.AlignmentFlag.AlignLeft),
                           (self._points[-1][0], Qt.AlignmentFlag.AlignRight)):
            painter.setPen(QColor(look.muted))
            painter.drawText(
                QRectF(area.left(), area.bottom() + 4, area.width(), theme.px(ROOM_BELOW) - 4), side, _day(when)
            )
        line = QPen(QColor(self._color), 2)
        line.setJoinStyle(Qt.PenJoinStyle.RoundJoin)
        painter.setPen(line)
        painter.drawPolyline(QPolygonF([spot(*point) for point in self._points]))
        painter.setPen(Qt.PenStyle.NoPen)
        painter.setBrush(QColor(self._color))
        painter.drawEllipse(spot(*self._points[-1]), 4, 4)
        painter.end()

    def mouseMoveEvent(self, event) -> None:
        if len(self._points) < 2:
            return
        _, spot, *_ = self._place()
        x = event.position().x()
        when, value = min(self._points, key=lambda point: abs(spot(*point).x() - x))
        text = f"{_day(when)} {datetime.fromtimestamp(when):%H:%M}: {self._written(value)}"
        QToolTip.showText(event.globalPosition().toPoint(), text, self)


def _day(when: float) -> str:
    return f"{datetime.fromtimestamp(when):%d.%m.%Y}"
