"""How good a substat is, as a colour: red for a low roll or one that the build has no use for, over
yellow to green for the highest roll there is."""

from __future__ import annotations

from html import escape
from typing import Collection as Ids, Iterable

from PySide6.QtCore import QRectF, Qt
from PySide6.QtGui import QTextDocument
from PySide6.QtWidgets import QStyle, QStyledItemDelegate, QStyleOptionViewItem

from forge_master.domain.item import Substat
from forge_master.domain.stats import StatCatalog
from forge_master.ui import theme

RICH = Qt.ItemDataRole.UserRole


def share(substat: Substat, catalog: StatCatalog, wanted: Ids[str]) -> float:
    """From 0 to 100. Without any wanted substats, each of them counts."""
    if wanted and substat.stat_id not in wanted:
        return 0.0
    return min(100.0, 100.0 * substat.magnitude / catalog.get(substat.stat_id).max_value)


def rich(
    substats: Iterable[Substat], catalog: StatCatalog, wanted: Ids[str], between: str = ", ",
    colored: bool = True,
) -> str:
    """The substats in a line, with coloured numbers, for a label that shows rich text. Not ``colored`` on
    a ground that is a strong colour itself, where neither red nor green can be read."""
    look = theme.look()

    def color(s: Substat) -> str:
        return f"color: {look.shade(share(s, catalog, wanted))}; " if colored else ""

    return between.join(
        f"{escape(catalog.get(s.stat_id).display_name)} "
        f'<span style="{color(s)}font-weight: 700;">{s.magnitude:g}%</span>'
        for s in substats
    )


class RichDelegate(QStyledItemDelegate):
    """Draws the rich text that a cell of a table has besides its plain one."""

    def paint(self, painter, option, index) -> None:
        text = index.data(RICH)
        if not text:
            super().paint(painter, option, index)
            return
        option = QStyleOptionViewItem(option)
        self.initStyleOption(option, index)
        option.text = ""
        style = option.widget.style()
        style.drawControl(QStyle.ControlElement.CE_ItemViewItem, option, painter, option.widget)
        document = QTextDocument()
        document.setDocumentMargin(0)
        document.setDefaultFont(option.font)
        document.setHtml(f'<span style="color: {theme.look().text};">{text}</span>')
        place = style.subElementRect(QStyle.SubElement.SE_ItemViewItemText, option, option.widget)
        painter.save()
        painter.translate(place.left() + 3, place.top() + (place.height() - document.size().height()) / 2)
        document.drawContents(painter, QRectF(0, 0, place.width() - 3, place.height()))
        painter.restore()
