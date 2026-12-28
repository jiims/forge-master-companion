from __future__ import annotations

from PySide6.QtCore import QSize, Signal, Slot
from PySide6.QtWidgets import (
    QComboBox,
    QDoubleSpinBox,
    QGridLayout,
    QLabel,
    QLineEdit,
    QVBoxLayout,
    QWidget,
)

from forge_master.domain.profile import DEFAULT_MINIMUM_GAIN, Goal
from forge_master.domain.stats import StatCatalog
from forge_master.game.amounts import format_amount, parse_amount
from forge_master.game.combat import DEFAULT_WINDUP, BuildStats, estimate
from forge_master.game.skills import BY_ID, SKILLS, SLOTS, Skill
from forge_master.ui import theme
from forge_master.ui import pictures
from forge_master.ui.scan_pages import ScanBar
from forge_master.ui.translations import Translator
from forge_master.ui.widgets import Switch, button, card, label, row, scrolled, segment

STAT_COLUMNS = 3
FIELD_WIDTH = 104
PICTURE = 24
FIGURES = ("dps", "hps", "toughness", "skills")


class BuildPage(QWidget):
    """The player's own totals, which "best for my build" judges every item against."""

    changed = Signal()

    def __init__(self, catalog: StatCatalog, translate: Translator) -> None:
        super().__init__()
        self._catalog = catalog
        self._translate = translate
        self._windup = DEFAULT_WINDUP
        # Setting the controls up fires their change signals before the page is complete.
        self._loading = True

        layout = QVBoxLayout(self)
        layout.setSpacing(16)
        layout.addWidget(self._build_result())
        content = QWidget()
        column = QVBoxLayout(content)
        column.setContentsMargins(0, 0, 0, 0)
        column.setSpacing(16)
        column.addWidget(self._build_goal())
        column.addWidget(self._build_totals())
        column.addWidget(self._build_skills())
        column.addStretch(1)
        layout.addWidget(scrolled(content), stretch=1)
        self._loading = False

    def _build_result(self) -> QWidget:
        hero, column = card("hero", spacing=8)
        self.scan_bar = ScanBar(self._translate, ("scan_build", "scan_build_button"))
        self._figures, self._figure_names = {}, {}
        line = row(spacing=34)
        for name in FIGURES:
            self._figures[name], self._figure_names[name] = label("figure"), label("small")
            pair = QVBoxLayout()
            pair.setSpacing(0)
            pair.addWidget(self._figures[name])
            pair.addWidget(self._figure_names[name])
            line.addLayout(pair)
        self._result = label("headline", wrap=True)
        line.addWidget(self._result, stretch=1)
        line.addStretch(0)
        line.addWidget(self.scan_bar)
        column.addLayout(line)
        column.addWidget(self.scan_bar.status)
        return hero

    def _build_goal(self) -> QWidget:
        self._goal_card, column = card(margin=18)
        self._goal_title = label("heading")
        self._goals = {goal: button() for goal in Goal}
        choice, self._goal_choice = segment(self._goals.values(), self)
        for made in self._goals.values():
            made.toggled.connect(self._on_change)
        self._gain_label = label("muted")
        self._gain = QDoubleSpinBox()
        self._gain.setRange(0, 100)
        self._gain.setDecimals(1)
        self._gain.setSuffix(" %")
        self._gain.setButtonSymbols(QDoubleSpinBox.ButtonSymbols.NoButtons)
        self._gain.setValue(DEFAULT_MINIMUM_GAIN)
        theme.make_room(self._gain, width=FIELD_WIDTH)
        self._gain.valueChanged.connect(self._on_change)
        self._gain_label.setBuddy(self._gain)
        column.addLayout(row(self._goal_title, choice, None, self._gain_label, self._gain, spacing=16))
        self._goals[Goal.BALANCED].setChecked(True)
        return self._goal_card

    def _build_totals(self) -> QWidget:
        self._totals_card, column = card()
        self._totals_title = label("heading")
        self._damage_label, self._health_label = label("muted"), label("muted")
        self._damage, self._health = QLineEdit(), QLineEdit()
        self._ranged = Switch()
        self._ranged.toggled.connect(self._on_change)
        column.addWidget(self._totals_title)
        line = row(spacing=12)
        for name, field, example in (
            (self._damage_label, self._damage, "12.3m"), (self._health_label, self._health, "98.7m")
        ):
            field.setPlaceholderText(example)
            theme.make_room(field, width=FIELD_WIDTH + 20)
            field.textChanged.connect(self._on_change)
            name.setBuddy(field)
            line.addWidget(name)
            line.addWidget(field)
            line.addSpacing(14)
        line.addWidget(self._ranged)
        line.addStretch(1)
        column.addLayout(line)

        grid = QGridLayout()
        grid.setHorizontalSpacing(12)
        grid.setVerticalSpacing(9)
        self._stat_labels: dict[str, QLabel] = {}
        self._stats: dict[str, QDoubleSpinBox] = {}
        rows = -(-len(self._catalog) // STAT_COLUMNS)
        for index, definition in enumerate(self._catalog):
            name, box = label("muted"), QDoubleSpinBox()
            box.setRange(0, 9999)
            box.setDecimals(2)
            box.setSuffix(" %")
            box.setSpecialValueText("-")
            box.setButtonSymbols(QDoubleSpinBox.ButtonSymbols.NoButtons)
            theme.make_room(box, width=FIELD_WIDTH)
            box.valueChanged.connect(self._on_change)
            place, line_number = 3 * (index // rows), index % rows
            name.setBuddy(box)
            grid.addWidget(name, line_number, place)
            grid.addWidget(box, line_number, place + 1)
            grid.setColumnStretch(place + 2, 1)
            self._stat_labels[definition.id], self._stats[definition.id] = name, box
        column.addLayout(grid)
        return self._totals_card

    def _build_skills(self) -> QWidget:
        self._skills_card, column = card()
        self._skills_title, self._skills_hint = label("heading"), label("small", wrap=True)
        column.addWidget(self._skills_title)
        column.addWidget(self._skills_hint)
        self._skills: list[tuple[QComboBox, QLabel, QLineEdit, QLabel, QLineEdit]] = []
        for _ in range(SLOTS):
            choice = QComboBox()
            theme.make_room(choice, least=230)
            choice.addItem("", None)
            for skill in reversed(SKILLS):
                choice.addItem(f"{skill.name} ({skill.rarity})", skill.id)
            choice.setIconSize(QSize(PICTURE, PICTURE))
            damage, health = QLineEdit(), QLineEdit()
            for field in (damage, health):
                theme.make_room(field, width=FIELD_WIDTH + 20)
                field.textChanged.connect(self._on_change)
            line = (choice, label("muted"), damage, label("muted"), health)
            line[1].setBuddy(damage)
            line[3].setBuddy(health)
            choice.currentIndexChanged.connect(self._show_skill_fields)
            choice.currentIndexChanged.connect(self._on_change)
            self._skills.append(line)
            column.addLayout(row(*line, None, spacing=12))
        self.draw_skills()
        self._show_skill_fields()
        self._limits = label("small", wrap=True)
        column.addWidget(self._limits)
        return self._skills_card

    def draw_skills(self) -> None:
        """Their pictures, which change with every ascension."""
        for choice, *_ in self._skills:
            for index in range(choice.count()):
                if choice.itemData(index) is not None:
                    choice.setItemIcon(index, pictures.icon("skill", BY_ID[choice.itemData(index)].name, PICTURE))

    @Slot()
    def _show_skill_fields(self) -> None:
        """Only for what the popup of the chosen skill prints."""
        for choice, damage_label, damage, health_label, health in self._skills:
            info = BY_ID.get(choice.currentData())
            for name, field, printed in (
                (damage_label, damage, info and info.damage), (health_label, health, info and info.health)
            ):
                name.setVisible(bool(printed))
                field.setVisible(bool(printed))

    def allow_changes(self, allowed: bool) -> None:
        for group in (self._goal_card, self._totals_card, self._skills_card):
            group.setEnabled(allowed)

    def retranslate(self) -> None:
        translate = self._translate
        self.scan_bar.retranslate("build")
        for name in FIGURES:
            self._figure_names[name].setText(translate(f"build_{name}"))
        self._totals_title.setText(translate("build_totals"))
        self._damage_label.setText(translate("total_damage"))
        self._health_label.setText(translate("total_health"))
        self._ranged.setText(translate("build_ranged"))
        self._goal_title.setText(translate("build_goal"))
        for goal, made in self._goals.items():
            made.setText(translate(f"goal_{goal.value}"))
        self._gain_label.setText(translate("minimum_gain"))
        self._limits.setText(translate("build_limits"))
        self._skills_title.setText(translate("build_my_skills"))
        self._skills_hint.setText(translate("build_skills_hint"))
        for number, (choice, damage_label, _, health_label, _) in enumerate(self._skills, 1):
            choice.setAccessibleName(f"{translate('build_my_skills')} {number}")
            choice.setItemText(0, translate("build_no_skill"))
            damage_label.setText(translate("skill_damage"))
            health_label.setText(translate("skill_health"))
        for definition in self._catalog:
            self._stat_labels[definition.id].setText(definition.display_name)
        self._refresh()

    @property
    def goal(self) -> Goal:
        return next(goal for goal, made in self._goals.items() if made.isChecked())

    @property
    def ranged(self) -> bool:
        return self._ranged.isChecked()

    @property
    def minimum_gain(self) -> float:
        return self._gain.value()

    @property
    def skills(self) -> tuple[Skill, ...]:
        """Those with every number that they need."""
        found = []
        for choice, _, damage_field, _, health_field in self._skills:
            info = BY_ID.get(choice.currentData())
            if info is None:
                continue
            damage = parse_amount(damage_field.text()) if info.damage else 0.0
            health = parse_amount(health_field.text()) if info.health else 0.0
            if damage is not None and health is not None:
                found.append(Skill(info.id, damage, health))
        return tuple(found)

    @property
    def build(self) -> BuildStats | None:
        damage, health = parse_amount(self._damage.text()), parse_amount(self._health.text())
        if damage is None or health is None:
            return None
        substats = {stat_id: box.value() for stat_id, box in self._stats.items() if box.value()}
        return BuildStats(damage, health, self._ranged.isChecked(), substats, self._windup, self.skills)

    def load(self, build: BuildStats | None, goal: Goal, minimum_gain: float) -> None:
        self._loading = True
        try:
            self._goals[goal].setChecked(True)
            self._gain.setValue(minimum_gain)
            if build is not None:
                self._windup = build.windup
                self._damage.setText(format_amount(build.total_damage))
                self._health.setText(format_amount(build.total_health))
                self._ranged.setChecked(build.is_ranged)
                for stat_id, box in self._stats.items():
                    box.setValue(build.substats.get(stat_id, 0.0))
                self._load_skills(build.skills)
        finally:
            self._loading = False
        self._refresh()

    def set_skills(self, skills: tuple[Skill, ...]) -> None:
        self._loading = True
        try:
            self._load_skills(skills)
        finally:
            self._loading = False
        self._refresh()

    def _load_skills(self, skills: tuple[Skill, ...]) -> None:
        if skills == self.skills:
            return  # and one that is half entered stays
        for index, (choice, _, damage, _, health) in enumerate(self._skills):
            skill = skills[index] if index < len(skills) else None
            choice.setCurrentIndex(0 if skill is None else choice.findData(skill.id))
            damage.setText(format_amount(skill.damage) if skill is not None and skill.damage else "")
            health.setText(format_amount(skill.health) if skill is not None and skill.health else "")

    @Slot()
    def _on_change(self) -> None:
        if not self._loading:
            self._refresh()
            self.changed.emit()

    def _refresh(self) -> None:
        build = self.build
        for name in FIGURES:
            known = build is not None and (name != "skills" or bool(build.skills))
            self._figures[name].setVisible(known)
            self._figure_names[name].setVisible(known)
        self._result.setVisible(build is None)
        self._result.setText(self._translate("build_empty"))
        if build is None:
            return
        figures = estimate(build)
        for name, value in (
            ("dps", figures.dps), ("hps", figures.hps), ("toughness", figures.effective_health)
        ):
            self._figures[name].setText(format_amount(value))
        self._figures["skills"].setText(f"{100 * figures.skill_dps / figures.dps:.0f}%" if figures.dps else "-")
