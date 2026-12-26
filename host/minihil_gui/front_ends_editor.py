"""Table of the circuits between the pins of the board and the ECU."""

import re

from PySide6.QtWidgets import QLabel, QVBoxLayout, QWidget

from minihil.config.profiletext import FRONT_ENDS

from .expectation import is_number, plain
from .profile_sheet import EntriesEditor, Entry, ProfileModel, with_palette
from .signal_kinds import numbered
from .signal_options import SWITCH_TEXTS
from .style import ACCENT
from .widgets import ComboBox, NumberBox, tool_button

NUMBER, NAME, TYPE, GAIN, EFFECT, USERS, STATE = range(7)
_TITLES = ("#", "Ad", "Tür", "Kazanç", "Ne yapar", "Kullanan sinyaller", "Durum")
_WIDTHS = (40, 130, 130, 76, 300, None, 84)
_GAIN = "gain"
_KINDS = [("Kazanç", _GAIN), ("GND'ye anahtar", "gnd"), ("VBAT'a anahtar", "vbat")]
_NAME = re.compile(r"[A-Za-z][A-Za-z0-9_]*")


class FrontEndsEditor(EntriesEditor):
    SECTION, NAME, STATE = FRONT_ENDS, NAME, STATE

    def __init__(self, model: ProfileModel) -> None:
        super().__init__(model, _TITLES, _WIDTHS, "Profilin ön devreleri")
        palette = QWidget(objectName="palette")
        column = QVBoxLayout(palette, spacing=4)
        column.setContentsMargins(0, 2, 0, 0)
        self.add = {}
        for name, hint, new, fields in (
                (_GAIN, "Ekle: kazanç devresi, analog sinyalin ve girişlerin voltajını ölçekler", "amp", {"gain": 1}),
                ("switch", "Ekle: anahtar, dijital ve PWM çıkışıyla ECU girişini GND'ye veya VBAT'a bağlar", "sw",
                 {"switch": "gnd"})):
            button = self.add[name] = tool_button(name, hint, color=ACCENT)
            button.clicked.connect(lambda _=False, new=new, fields=fields: self.insert(new, fields))
            column.addWidget(button)
        column.addStretch()
        box = QVBoxLayout(self, spacing=6)
        box.setContentsMargins(0, 0, 0, 0)
        box.addWidget(self.message)
        box.addLayout(with_palette(palette, self.table), 1)

    def _users(self, name: str) -> list[str]:
        return [signal for signal, fields in self.model.doc.signals.items()
                if isinstance(fields, dict) and fields.get("front_end") == name]

    def _fill_rows(self) -> None:
        for name, fields in self.entries.items():
            entry = Entry(name, fields)
            fields = fields if isinstance(fields, dict) else {}
            kind = ComboBox("Tür")
            kind.show_items(_KINDS, _GAIN if "gain" in fields else fields.get("switch"))
            kind.activated.connect(lambda _=0, entry=entry, kind=kind: self._change_kind(entry, kind.currentData()))
            users = ", ".join(self._users(name))
            cells = {NAME: self._name_cell(entry, "Bu devreyi kullanan sinyallerde ad kendiliğinden değişir"), TYPE: kind,
                     USERS: QLabel(users, objectName="cell", toolTip=users)}
            effect = SWITCH_TEXTS.get(fields.get("switch"), "")
            if "gain" in fields:
                gain = fields["gain"] if is_number(fields["gain"]) else 0
                box = cells[GAIN] = NumberBox(0, 1e6, 6, "Kazanç")
                box.setValue(gain)
                box.valueChanged.connect(lambda value, entry=entry: self._replace(entry.name, {"gain": plain(value)}))
                effect = f"ECU voltajı = kart voltajı × {gain:g}"
            cells[EFFECT] = QLabel(effect[:1].upper() + effect[1:], objectName="cell")
            self._add_entry(entry, cells)

    def _show_options(self) -> None:
        for button in self.add.values():
            button.setEnabled(self.model.doc is not None)

    def _change_kind(self, entry: Entry, kind: str) -> None:
        if kind != _GAIN:
            self._replace(entry.name, {"switch": kind})
        elif not (isinstance(entry.fields, dict) and "gain" in entry.fields):
            self._replace(entry.name, {"gain": 1})

    def _clean_name(self, text: str) -> str:
        if not _NAME.fullmatch(text):
            raise ValueError("ön devre adı harfle başlar, yalnız İngilizce harf, rakam ve _ içerir")
        return text

    def insert(self, new: str, fields: dict) -> None:
        self._settle()
        self._insert(numbered(new, self.entries), dict(fields))

    def remove(self) -> None:
        self._settle()
        entry = self.current
        if entry and (users := self._users(entry.name)):
            self._say(f"{entry.name} silinemez, kullanan sinyaller var: {', '.join(users)}")
            return
        super().remove()
