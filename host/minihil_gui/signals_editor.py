"""Table of the profile's signals: the outputs to the ECU, then the inputs from it."""

import re
from typing import Any

from PySide6.QtCore import Qt
from PySide6.QtGui import QColor
from PySide6.QtWidgets import QFrame, QLabel, QVBoxLayout, QWidget

from minihil.config.profiletext import SIGNALS

from .expectation import is_number, plain, range_of
from .pins import PinChoice, best_pin, pin_choices
from .profile_sheet import EntriesEditor, Entry, ProfileModel, with_palette
from .sheet import RowName
from .signal_kinds import BROKEN, INPUTS, KINDS, OUTPUTS, default_limits, fits, kind_of, new_fields, new_name, unit_of
from .signal_kinds import with_fields, with_front_end, with_unit, words
from .signal_options import SignalOptions
from .style import ACCENT, GREY, RED
from .widgets import ComboBox, EntryEdit, NumberBox, ShortCombo, tool_button

NUMBER, TYPE, NAME, PIN, FRONT_END, UNIT, INITIAL, LIMITS, STATE = range(9)
_TITLES = ("#", "Tip / Sinyal", "", "Pin", "Ön devre", "Birim", "Başlangıç", "Sınırlar", "Durum")
_WIDTHS = (40, 92, 200, 76, 110, 60, 96, None, 84)
_GROUPS = {OUTPUTS: "Çıkışlar (karttan ECU'ya)", INPUTS: "Girişler (ECU'dan karta)", BROKEN: "Hatalı sinyaller"}
_NAME = re.compile(r"[A-Z][A-Z0-9_]*")
_LIMIT = 1e9


class PinCombo(ShortCombo):
    """The list of pins is made when it opens, because it depends on all other signals."""

    def __init__(self, pin: str, offers) -> None:
        super().__init__("Pin")
        self._offers = offers
        self._pin = pin
        self.show_items([(pin, pin)] if pin else [], pin)
        self.setMaxVisibleItems(16)

    def showPopup(self) -> None:
        choices: list[PinChoice] = self._offers()
        self.show_items([(f"{choice.name}    {choice.text}", choice.name) for choice in choices], self._pin)
        for row, choice in enumerate(choices):
            if not choice.free:
                self.model().item(row).setEnabled(False)
                self.model().item(row).setForeground(QColor(GREY))
        view = self.view()
        view.setMinimumWidth(view.sizeHintForColumn(0) + 32)  # and the scroll bar
        super().showPopup()


class SignalsEditor(EntriesEditor):
    SECTION, NAME, STATE = SIGNALS, NAME, STATE

    def __init__(self, model: ProfileModel) -> None:
        super().__init__(model, _TITLES, _WIDTHS, "Profilin sinyalleri")
        self.options = SignalOptions()
        self.options.changed.connect(self._change_option)
        box = QVBoxLayout(self, spacing=6)
        box.setContentsMargins(0, 0, 0, 0)
        box.addWidget(self.message)
        box.addLayout(with_palette(self._build_palette(), self.table), 1)
        box.addWidget(QLabel("Seçili sinyalin ayarları", objectName="dockTitle"))
        box.addWidget(self.options)

    def _build_palette(self) -> QWidget:
        palette = QWidget(objectName="palette")
        column = QVBoxLayout(palette, spacing=4)
        column.setContentsMargins(0, 2, 0, 0)
        self.add = {}
        for name, kind in KINDS.items():
            if name == "gpio_in":
                line = QFrame(objectName="separator")
                line.setFixedSize(24, 1)
                column.addWidget(line, 0, Qt.AlignmentFlag.AlignHCenter)
            button = self.add[name] = tool_button(kind.icon, f"Ekle: {kind.hint}", color=ACCENT)
            button.clicked.connect(lambda _=False, name=name: self.insert(name))
            column.addWidget(button)
        column.addStretch()
        return palette

    # ---- Rows ----

    def _fill_rows(self) -> None:
        groups: dict[str, list[Entry]] = {OUTPUTS: [], INPUTS: [], BROKEN: []}
        for name, fields in self.entries.items():
            kind = kind_of(fields)
            group = KINDS[kind].group if kind else BROKEN
            groups[group].append(Entry(name, fields, group))
        for group, entries in groups.items():
            if group == BROKEN and not entries:
                continue
            self.add_heading(group, group, _GROUPS[group], len(entries), STATE)
            for entry in entries:
                self._add_entry(entry, self._cells(entry))

    def _cells(self, entry: Entry) -> dict[int, QWidget]:
        cells = {NAME: self._name_cell(entry, "Testler sinyali bu adla kullanır: ad değişirse testlerde de değiştir")}
        kind, fields = kind_of(entry.fields), entry.fields
        if not kind:
            broken = RowName("broken", RED, "Hatalı")
            broken.setToolTip("Bu sinyalin yazımı bozuk veya tipi bilinmiyor: sil ve yeniden ekle")
            return {TYPE: broken, **cells}
        cells[TYPE] = RowName(KINDS[kind].icon, ACCENT, KINDS[kind].text)
        cells[TYPE].setToolTip(KINDS[kind].hint)
        cells[PIN] = PinCombo(str(fields.get("pin") or ""), lambda: self._pins(entry))
        cells[PIN].activated.connect(lambda: self._set(entry, pin=cells[PIN].currentData()))
        cells[FRONT_END] = self._front_end_cell(entry, kind)
        if KINDS[kind].base_unit:
            cells[UNIT] = EntryEdit("Birim")
            cells[UNIT].show_value(unit_of(fields))
            cells[UNIT].setToolTip(f"{KINDS[kind].base_unit} dışındaki bir birim için dönüşüm noktaları gerekir, "
                                   "ilk noktalar kendiliğinden eklenir")
            cells[UNIT].entered.connect(lambda text: self._change_unit(entry, cells[UNIT], text))
        if "initial" in KINDS[kind].model.model_fields:
            cells[INITIAL] = self._initial_cell(entry, kind)
        if KINDS[kind].limits:
            cells[LIMITS] = self._limits_cell(entry, kind)
        return cells

    def _pins(self, entry: Entry) -> list[PinChoice]:
        hardware = self.model.hardware
        return pin_choices(entry.name, kind_of(entry.fields), self.entries, hardware) if hardware else []

    def _front_end_cell(self, entry: Entry, kind: str) -> ComboBox:
        combo = ShortCombo("Ön devre")
        names = [name for name, front_end in self.model.doc.front_ends.items() if fits(kind, front_end)]
        combo.show_items([("yok", "")] + [(name, name) for name in names], str(entry.fields.get("front_end") or ""))
        combo.setToolTip("Kart pini ile ECU arasındaki devre, Ön devreler sekmesinde tanımlanır")
        combo.activated.connect(
            lambda: self._replace(entry.name, with_front_end(entry.fields, combo.currentData() or None)))
        return combo

    def _initial_cell(self, entry: Entry, kind: str) -> QWidget:
        value = entry.fields.get("initial")
        hint = "Çıkışlar açılınca verilen ilk değer"
        if kind == "gpio_out":
            combo = ComboBox("Başlangıç")
            combo.show_items(words(entry.fields), value)
            combo.setToolTip(hint)
            combo.activated.connect(lambda: self._set(entry, initial=combo.currentData()))
            return combo
        box = NumberBox(-_LIMIT, _LIMIT, 6, "Başlangıç")
        box.setSuffix(f" {unit_of(entry.fields)}")
        box.setValue(value if is_number(value) else 0)
        box.setToolTip(hint + ("; 0 sinyal yok demektir" if kind == "pwm_out" and "points" not in entry.fields else ""))
        box.valueChanged.connect(lambda number: self._set(entry, initial=plain(number)))
        return box

    def _limits_cell(self, entry: Entry, kind: str) -> EntryEdit:
        unit, value = KINDS[kind].base_unit, entry.fields.get(KINDS[kind].limits)
        edit = EntryEdit("Sınırlar")
        known = isinstance(value, list) and len(value) == 2 and all(map(is_number, value))
        edit.show_value(_range_text(value, unit) if known else "" if value is None else str(value))
        usual = default_limits(entry.fields, self.model.doc.front_ends, self.model.hardware)
        edit.setPlaceholderText(_range_text(usual, unit) if usual else "")
        edit.setToolTip(f"ECU'ya bunun dışında bir değer hiç verilmez, örnek: 0.5 … 4.5 {unit}\n"
                        "Boş bırakılırsa kartın kendi sınırları geçerlidir")
        edit.entered.connect(lambda text: self._change_limits(entry, edit, text))
        return edit

    def _show_options(self) -> None:
        entry = self.current
        doc = self.model.doc
        for button in self.add.values():
            button.setEnabled(doc is not None and self.model.hardware is not None)
        if self._refill.isActive():
            return  # shown again right after it
        self.options.show_signal(kind_of(entry.fields) if entry else "", entry.fields if entry else {},
                                 doc.front_ends if doc else {}, self.model.hardware)

    # ---- Edits ----

    def _set(self, entry: Entry, **changes: Any) -> None:
        self._replace(entry.name, with_fields(entry.fields, changes))

    def _change_option(self, key: str, value: Any) -> None:
        group, name = self._selected or ("", "")
        if name in self.entries:  # the row may wait for its new content
            self._replace(name, with_fields(self.entries[name], {key: value}))

    def _change_unit(self, entry: Entry, edit: EntryEdit, unit: str) -> None:
        fields = with_unit(entry.fields, unit, self.model.doc.front_ends, self.model.hardware)
        edit.show_value(unit_of(fields))
        self._replace(entry.name, fields)

    def _change_limits(self, entry: Entry, edit: EntryEdit, text: str) -> None:
        kind = KINDS[kind_of(entry.fields)]
        limits = range_of(text, kind.base_unit) if text else None
        if text and (limits is None or limits[0] >= limits[1]):
            self._say(f"{entry.name}, '{text}': sınırlar küçükten büyüğe iki sayı olmalı, "
                      f"örnek: 0.5 … 4.5 {kind.base_unit}")
            edit.refuse()
            return
        self._say("")
        edit.show_value(_range_text(limits, kind.base_unit) if limits else "")
        self._set(entry, **{kind.limits: limits})

    def _clean_name(self, text: str) -> str:
        name = re.sub(r"[\s-]+", "_", text).upper()
        if not _NAME.fullmatch(name):
            raise ValueError("sinyal adı harfle başlar, yalnız İngilizce harf, rakam ve _ içerir")
        return name

    def insert(self, kind: str) -> None:
        """Add a signal on the free pin that is least useful for others."""
        self._settle()
        hardware = self.model.hardware
        name = new_name(kind, self.entries)
        pin = best_pin(pin_choices(name, kind, self.entries, hardware), hardware)
        if pin is None:
            self._say(f"{KINDS[kind].hint.partition(':')[0]} eklenemedi: bu tip için boş pin kalmadı.")
            return
        self._insert(name, new_fields(kind, pin, hardware), KINDS[kind].group)


def _range_text(limits: tuple | list, unit: str) -> str:
    return f"{plain(limits[0])} … {plain(limits[1])} {unit}"
