from pathlib import Path
from shutil import copy
from tempfile import TemporaryDirectory
import unittest
from unittest.mock import patch

from gui_case import GuiCase, WindowCase

from PySide6.QtCore import QSettings, Qt
from PySide6.QtTest import QTest
from PySide6.QtWidgets import QComboBox

from minihil.config import load_plan
from minihil_gui import front_ends_editor as circuits
from minihil_gui.profile_page import ProfilePage
from minihil_gui.signals_editor import FRONT_END, INITIAL, LIMITS, NAME, PIN, TYPE, UNIT
from minihil_gui.window import MainWindow
from test_testcase import ROOT

SMALL = """# keep this comment
format: 0
profile: {id: small, name: Small one, hardware: stm32f407_disco}
front_ends:
  amp: {gain: 2}  # keep this too
signals:
  # ---- Outputs ----
  LAMP: {type: gpio_out, pin: PD8, initial: low}
  SPEED: {type: pwm_out, pin: PE9, initial: 100}
  # ---- Inputs ----
  LEVEL: {type: adc_in, pin: PC1, front_end: amp}
"""


class ProfileCase(GuiCase):
    def make_folder(self, **files: str) -> Path:
        folder = TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        root = Path(folder.name)
        for name in ("hardware", "profiles"):
            (root / name).mkdir()
        for path in (ROOT / "hardware").glob("*.yaml"):
            copy(path, root / "hardware")
        self.folder = root / "profiles"
        for name, text in files.items():
            (self.folder / f"{name}.yaml").write_text(text, encoding="utf-8", newline="\n")
        return self.folder

    def read(self, name: str = "small") -> str:
        return (self.folder / f"{name}.yaml").read_bytes().decode()


class PageCase(ProfileCase):
    def setUp(self) -> None:
        self.start(small=SMALL)

    def start(self, **files: str) -> None:
        self.page = ProfilePage(self.make_folder(**files))
        self.addCleanup(self.page.deleteLater)
        self.questions, self.answer = [], True
        self.page._ask = lambda question: self.questions.append(question) or self.answer
        self.sent = []
        self.page.send_requested.connect(self.sent.append)
        self.signals, self.front_ends = self.page.signals, self.page.front_ends
        self.page.show()

    def settle(self) -> None:
        """What the timers do a moment later."""
        for editor in (self.signals, self.front_ends):
            if editor._refill.isActive():
                editor._fill()
        self.page._check_text()

    def row(self, name: str, editor=None) -> int:
        return next(row for row, entry in enumerate((editor or self.signals).rows) if entry and entry.name == name)

    def cell(self, name: str, column: int, editor=None):
        return (editor or self.signals).table.cellWidget(self.row(name, editor), column)

    def type(self, widget, text: str) -> None:
        widget.setFocus()
        widget.selectAll()
        QTest.keyClicks(widget, text) if text else QTest.keyClick(widget, Qt.Key.Key_Delete)
        QTest.keyClick(widget, Qt.Key.Key_Return)
        self.settle()

    def choose(self, combo: QComboBox, data: str) -> None:
        index = combo.findData(data)
        self.assertGreaterEqual(index, 0, data)
        combo.setCurrentIndex(index)
        combo.activated.emit(index)
        self.settle()

    def pins(self, name: str) -> QComboBox:
        """The list of pins as it is when it is open."""
        combo = self.cell(name, PIN)
        with patch.object(QComboBox, "showPopup"):
            combo.showPopup()
        return combo

    def names(self) -> list[str]:
        return [entry.name if entry else "" for entry in self.signals.rows]

    def fields(self, name: str) -> dict:
        return self.page.model.doc.signals[name]

    def states(self, editor=None) -> dict[str, str]:
        editor = editor or self.signals
        return {entry.name: editor.table.cellWidget(row, editor.STATE).text()
                for row, entry in enumerate(editor.rows) if entry}


class SignalsTests(PageCase):
    def test_shipped_profiles(self):
        page = ProfilePage()
        self.addCleanup(page.deleteLater)
        self.assertEqual(page.folder, ROOT / "profiles")
        for number, file in enumerate(page.files):
            page.table.selectRow(number)
            with self.subTest(profile=file.path.name):
                self.assertEqual({entry.name for entry in page.signals.rows if entry}, set(page.model.doc.signals))
                self.assertIn("Profil geçerli", page.verdict.text())
                self.assertIsNone(file.draft)

    def test_cells(self):
        self.assertEqual(self.names(), ["", "LAMP", "SPEED", "", "LEVEL"])
        self.assertEqual(self.cell("SPEED", TYPE).text(), "PWM")
        self.assertEqual(self.cell("SPEED", NAME).text(), "SPEED")
        self.assertEqual(self.cell("SPEED", UNIT).text(), "Hz")
        self.assertEqual(self.cell("SPEED", INITIAL).text(), "100 Hz")
        self.assertEqual(self.cell("SPEED", LIMITS).placeholderText(), "1 … 100000 Hz")
        self.assertEqual(self.cell("LAMP", INITIAL).currentText(), "low")
        self.assertIsNone(self.cell("LAMP", UNIT))
        self.assertIsNone(self.cell("LEVEL", INITIAL))
        self.assertEqual(self.cell("LEVEL", FRONT_END).currentData(), "amp")

    def test_an_edit_changes_only_its_field(self):
        self.type(self.cell("SPEED", INITIAL), "250")
        self.assertEqual(self.page._current.text, SMALL.replace("initial: 100", "initial: 250"))
        self.type(self.cell("SPEED", INITIAL), "100")
        self.assertIsNone(self.page._current.draft)

    def test_rename(self):
        self.type(self.cell("LAMP", NAME), "warning lamp")
        self.assertEqual(self.names()[1], "WARNING_LAMP")
        self.assertEqual(self.signals.current.name, "WARNING_LAMP")
        self.type(self.cell("SPEED", NAME), "LEVEL")
        self.assertIn("zaten kullanılıyor", self.signals.message.text())
        self.assertEqual(self.names(), ["", "WARNING_LAMP", "SPEED", "", "LEVEL"])
        self.type(self.cell("SPEED", NAME), "1st")
        self.assertIn("harfle başlar", self.signals.message.text())
        self.assertIn("SPEED", self.page.model.doc.signals)

    def test_pin_list(self):
        combo = self.pins("LAMP")
        self.assertEqual(combo.currentData(), "PD8")
        self.assertGreater(combo.count(), 40)
        used = combo.findData("PE9")
        self.assertIn("SPEED kullanıyor", combo.itemText(used))
        self.assertFalse(combo.model().item(used).isEnabled())
        self.choose(combo, "PD9")
        self.assertEqual(self.fields("LAMP")["pin"], "PD9")

    def test_front_end_changes_the_words_of_the_state(self):
        self.front_ends.insert("sw", {"switch": "gnd"})
        self.settle()
        self.choose(self.cell("LAMP", INITIAL), "high")
        combo = self.cell("LAMP", FRONT_END)
        self.assertEqual([combo.itemText(i) for i in range(combo.count())], ["yok", "sw_1"])
        self.choose(combo, "sw_1")
        self.assertEqual(self.fields("LAMP"), {"type": "gpio_out", "pin": "PD8", "initial": "closed", "front_end": "sw_1"})
        self.assertEqual(self.cell("LAMP", INITIAL).currentText(), "kapalı")
        self.choose(self.cell("LAMP", FRONT_END), "")
        self.assertEqual(self.fields("LAMP"), {"type": "gpio_out", "pin": "PD8", "initial": "high"})

    def test_limits(self):
        self.type(self.cell("SPEED", LIMITS), "10 - 5000")
        self.assertEqual(self.fields("SPEED")["limits_hz"], [10, 5000])
        self.assertEqual(self.cell("SPEED", LIMITS).text(), "10 … 5000 Hz")
        for wrong in ("5000 - 10", "10", "a - b"):
            self.type(self.cell("SPEED", LIMITS), wrong)
            self.assertIn("iki sayı", self.signals.message.text())
            self.assertEqual(self.fields("SPEED")["limits_hz"], [10, 5000])
        self.type(self.cell("SPEED", LIMITS), "")
        self.assertNotIn("limits_hz", self.fields("SPEED"))

    def test_unit_and_points(self):
        self.signals.select("LEVEL")
        points = self.signals.options.points
        self.assertTrue(points.none.isVisible() and not points.table.isVisible())
        self.type(self.cell("LEVEL", UNIT), "bar")
        self.assertEqual(self.fields("LEVEL")["points"], [[0, 0], [100, 6]])
        self.assertTrue(points.table.isVisible())
        self.assertFalse(points.remove.isEnabled())
        points.add.click()
        self.settle()
        self.assertEqual(self.fields("LEVEL")["points"], [[0, 0], [50, 3], [100, 6]])
        self.type(points.table.cellWidget(1, 1), "2.5")
        self.assertEqual(self.fields("LEVEL")["points"], [[0, 0], [50, 2.5], [100, 6]])
        self.assertNotIn("HATA", self.states().values())
        points.remove.click()
        self.settle()
        self.assertEqual(self.fields("LEVEL")["points"], [[0, 0], [100, 6]])
        self.type(self.cell("LEVEL", UNIT), "V")
        self.assertIsNone(self.page._current.draft)

    def test_options_of_each_type(self):
        for kind in ("dac_out", "gpio_in", "freq_in"):
            self.signals.insert(kind)
            self.settle()
        fields = {"LAMP": {"drive"}, "SPEED": {"duty", "drive"}, "LEVEL": {"samples"}, "ANALOG_OUT_1": set(),
                  "DIGITAL_IN_1": {"pull"}, "FREQ_IN_1": {"pull", "periods", "timeout_ms"}}
        for name, expected in fields.items():
            with self.subTest(signal=name):
                self.signals.select(name)
                options = self.signals.options
                self.assertEqual({key for key, box in options.fields.items() if box.isVisible()}, expected)
                self.assertTrue(options.pin.text().startswith(self.fields(name)["pin"]))
        self.signals.select("SPEED")
        self.type(self.signals.options.fields["duty"], "30")
        self.assertEqual(self.fields("SPEED")["duty"], 30)
        self.choose(self.signals.options.fields["drive"], "open_drain")
        self.assertEqual(self.fields("SPEED")["drive"], "open_drain")
        self.type(self.signals.options.fields["duty"], "50")
        self.assertNotIn("duty", self.fields("SPEED"))
        self.signals.table.selectRow(0)  # a heading has no settings
        self.assertFalse(self.signals.options.pin.isVisible())

    def test_add_every_type(self):
        self.signals.select("LAMP")
        for button in self.signals.add.values():
            button.click()
            self.settle()
        self.assertEqual(self.names(), ["", "LAMP", "DIGITAL_OUT_1", "ANALOG_OUT_1", "PWM_OUT_1", "SPEED",
                                        "", "LEVEL", "DIGITAL_IN_1", "ANALOG_IN_1", "FREQ_IN_1"])
        self.assertNotIn("HATA", self.states().values())
        self.assertIs(self.app.focusWidget() or self.cell("FREQ_IN_1", NAME), self.cell("FREQ_IN_1", NAME))
        for _ in range(2):
            self.signals.add["dac_out"].click()
            self.settle()
        self.assertIn("boş pin kalmadı", self.signals.message.text())

    def test_move_and_remove(self):
        self.signals.select("LAMP")
        self.assertFalse(self.page.up.isEnabled())
        self.page.down.click()
        self.settle()
        self.assertEqual(self.names(), ["", "SPEED", "LAMP", "", "LEVEL"])
        self.assertEqual((self.page.up.isEnabled(), self.page.down.isEnabled()), (True, False))
        self.page.up.click()
        self.settle()
        self.assertIsNone(self.page._current.draft)
        self.page.remove.click()
        self.settle()
        self.assertEqual(self.names(), ["", "SPEED", "", "LEVEL"])
        self.assertEqual(self.signals.current.name, "SPEED")
        for _ in range(2):
            self.signals.select(next(filter(None, self.names())))
            self.page.remove.click()
            self.settle()
        self.assertIn("signals: {}", self.page._current.text)
        self.assertIn("hiç sinyal yok", self.page.issues.rows[0].text)
        self.signals.add["gpio_out"].click()
        self.settle()
        self.assertIsNotNone(self.page._current.plan)

    def test_signals_with_errors(self):
        self.start(small=SMALL + "  RELAY: {type: relay, pin: PD1}\n  TEXT: 5\n  EMPTY: {type: dac_out}\n"
                                 "  ODD: {type: pwm_out, pin: 7, unit: 3, points: x, limits_hz: [a], initial: []}\n")
        self.assertEqual(self.names()[-3:], ["", "RELAY", "TEXT"])
        self.assertEqual({name for name, state in self.states().items() if state == "HATA"},
                         {"RELAY", "TEXT", "EMPTY", "ODD"})
        for name in ("RELAY", "TEXT", "EMPTY", "ODD"):
            self.signals.select(name)
            self.assertEqual(self.signals.current.name, name)
            self.page.remove.click()
            self.settle()
        self.assertEqual(self.page._current.text, SMALL)

    def test_fold(self):
        self.signals.select("LAMP")
        self.signals.table.cellWidget(0, TYPE).fold.click()
        self.assertTrue(self.signals.table.isRowHidden(1))
        self.assertIsNone(self.signals.current)
        self.signals.select("SPEED")  # as a message does
        self.assertFalse(self.signals.table.isRowHidden(1))


class FrontEndsTests(PageCase):
    def setUp(self) -> None:
        super().setUp()
        self.page.views.setCurrentIndex(1)

    def test_cells_and_edits(self):
        cell = lambda column: self.cell("amp", column, self.front_ends)
        self.assertEqual(cell(circuits.USERS).text(), "LEVEL")
        self.type(cell(circuits.GAIN), "11")
        self.assertEqual(cell(circuits.EFFECT).text(), "ECU voltajı = kart voltajı × 11")
        self.assertIn("amp: {gain: 11}  # keep this too", self.page._current.text)
        self.type(cell(circuits.NAME), "div_11")
        self.assertEqual(self.fields("LEVEL")["front_end"], "div_11")
        self.assertEqual(self.cell("LEVEL", FRONT_END).currentData(), "div_11")

    def test_kind(self):
        self.choose(self.cell("amp", circuits.TYPE, self.front_ends), "vbat")
        self.assertEqual(self.page.model.doc.front_ends, {"amp": {"switch": "vbat"}})
        self.assertIn("VBAT'a", self.cell("amp", circuits.EFFECT, self.front_ends).text())
        self.assertEqual(self.states()["LEVEL"], "HATA")
        self.choose(self.cell("amp", circuits.TYPE, self.front_ends), "gain")
        self.assertEqual(self.page.model.doc.front_ends, {"amp": {"gain": 1}})

    def test_add_and_remove(self):
        self.front_ends.select("amp")
        self.page.remove.click()
        self.assertIn("LEVEL", self.front_ends.message.text())
        for button in self.front_ends.add.values():
            button.click()
            self.settle()
        self.assertEqual(list(self.page.model.doc.front_ends), ["amp", "amp_1", "sw_1"])
        self.assertEqual(self.states(self.front_ends), {"amp": "", "amp_1": "UYARI", "sw_1": "UYARI"})
        for _ in range(2):
            self.page.remove.click()
            self.settle()
        self.assertIsNone(self.page._current.draft)


class FileTests(PageCase):
    def test_states_and_messages(self):
        self.start(bad=SMALL.replace("PD8", "PE9"), good=SMALL, warned=SMALL.replace("PC1", "PC3"))
        shown = [self.page.table.cellWidget(row, 1).text().split(">")[1].split("<")[0] for row in range(3)]
        self.assertEqual(shown, ["1 hata", "Geçerli", "1 uyarı"])
        self.assertEqual(self.states(), {"LAMP": "", "SPEED": "HATA", "LEVEL": ""})
        self.assertIn("düzeltilene kadar", self.page.verdict.text())
        row = self.page.issues.rows[0]
        self.assertEqual((row.place, row.text), (("signals", "SPEED"), "PE9 zaten LAMP tarafından kullanılıyor"))
        self.page.views.setCurrentIndex(2)
        QTest.mouseClick(row, Qt.MouseButton.LeftButton)
        self.assertEqual((self.page.views.currentIndex(), self.signals.current.name), (0, "SPEED"))
        self.page.table.selectRow(1)
        self.assertEqual((self.page.issues.rows, self.page.verdict.text()), ([], "Profil geçerli, hata yok"))

    def test_save_and_revert_keep_the_row(self):
        self.signals.select("SPEED")
        self.type(self.cell("SPEED", INITIAL), "250")
        self.assertEqual(self.page.name.text(), "small *")
        self.page.save_button.click()
        self.assertEqual(self.read(), SMALL.replace("initial: 100", "initial: 250"))
        self.assertEqual((self.page.name.text(), self.signals.current.name), ("small", "SPEED"))
        self.type(self.cell("SPEED", INITIAL), "300")
        self.page.revert.click()
        self.assertEqual((self.fields("SPEED")["initial"], self.signals.current.name), (250, "SPEED"))
        self.assertFalse(self.page.save_button.isEnabled())

    def test_half_typed_text_is_saved(self):
        edit = self.cell("LAMP", NAME)
        with patch.object(type(self.app), "focusWidget", return_value=edit):
            edit.setText("HORN")
            self.page.save()
        self.assertIn("HORN: {type: gpio_out", self.read())

    def test_new_profile(self):
        self.page.create("my_ecu")
        self.assertEqual(self.page._current.path.name, "my_ecu.yaml")
        self.signals.add["dac_out"].click()
        self.settle()
        self.assertTrue(self.page.save())
        plan = load_plan(self.folder / "my_ecu.yaml")
        self.assertEqual((plan.profile.profile.id, [bound.name for bound in plan.signals]), ("my_ecu", ["ANALOG_OUT_1"]))
        self.page.create("123")
        self.assertEqual(self.page.model.doc.info["id"], "123")
        self.page.create("a b")
        self.assertIn("harf", self.page.message.text())

    def test_delete(self):
        with patch("minihil_gui.documents._trash", side_effect=lambda path: path.unlink() or True):
            self.page.delete.click()
        self.assertEqual((self.questions, self.page.files), (["small.yaml Geri Dönüşüm Kutusu'na taşınsın mı?"], []))
        self.assertIn("yok", self.page.name.text())
        self.assertEqual(self.signals.rows, [])
        self.assertFalse(any(button.isEnabled() for button in self.signals.add.values()))

    def test_properties(self):
        self.page.views.setCurrentIndex(2)
        self.assertFalse(self.page.up.isEnabled() or self.page.remove.isEnabled())
        self.assertEqual((self.page.id.text(), self.page.board.currentData()), ("small", "stm32f407_disco"))
        self.type(self.page.title, "Other name")
        self.assertIn("name: Other name", self.page._current.text)
        self.type(self.page.title, "")
        self.assertEqual(self.page.title.text(), "Other name")

    def test_text_that_cannot_be_shown(self):
        self.start(small=SMALL, z_broken="signals: [", z_list="signals: [A]\n")
        for row in (1, 2):
            self.page.table.selectRow(row)
            self.assertIn("metin düzenleyicide", self.page.message.text())
            self.assertEqual(self.signals.rows, [])
            self.assertIn("hata", self.page.verdict.text())
        self.page.table.selectRow(0)
        self.assertEqual(self.page.message.text(), "")

    def test_missing_hardware_file(self):
        self.start(small=SMALL.replace("stm32f407_disco", "other"))
        self.assertIn("hata", self.page.verdict.text())
        self.assertFalse(self.signals.add["gpio_out"].isEnabled())
        self.assertEqual(self.pins("LAMP").count(), 0)
        self.choose(self.page.board, "stm32f407_disco")
        self.assertIn("geçerli", self.page.verdict.text())
        self.assertTrue(self.signals.add["gpio_out"].isEnabled())

    def test_file_changed_by_another_program(self):
        text = SMALL.replace("PD8", "PD9")
        (self.folder / "small.yaml").write_text(text, encoding="utf-8", newline="\n")
        self.page.hide()
        self.page.show()
        self.assertEqual(self.fields("LAMP")["pin"], "PD9")

    def test_send_needs_a_saved_valid_profile_and_a_board(self):
        self.assertIn("karta bağlan", self.page.send.toolTip())
        self.page.show_online(True)
        self.type(self.cell("SPEED", INITIAL), "250")
        self.assertFalse(self.page.send.isEnabled())
        self.assertIn("kaydet", self.page.send.toolTip())
        self.page.save()
        self.page.send.click()
        self.assertEqual(self.sent[0].profile.signals["SPEED"].initial, 250)
        self.assertFalse(self.page.send.isEnabled())
        self.page.show_applied(self.sent[0])
        self.assertIn("Karta gönderildi", self.page.verdict.text())
        self.type(self.cell("SPEED", INITIAL), "0")
        self.assertNotIn("Karta gönderildi", self.page.verdict.text())
        self.page.show_testing(True)
        self.page._revert()
        self.assertFalse(self.page.send.isEnabled())


class WindowTests(WindowCase, ProfileCase):
    def setUp(self) -> None:
        super().setUp()
        self.profiles = self.window.profiles
        self.profiles._ask = lambda question: True
        self.profiles.show_folder(self.make_folder(small=SMALL, loopback=(ROOT / "profiles/loopback.yaml").read_text("utf-8")))

    def test_send_to_the_board(self):
        self.connect()
        self.window._menu.button(1).click()
        self.assertIs(self.window.screens.currentWidget().widget(), self.profiles)
        self.profiles.send.click()
        self.wait(lambda: "loopback" in self.window.profile.text())
        self.assertIn("Karta gönderildi", self.profiles.verdict.text())
        self.assertEqual(len(self.board.channels), 8)
        self.assertIn("kapalı", self.window.outputs.text())
        self.assertTrue(self.window.live.enable.isEnabled())
        self.board.restart()
        self.wait(lambda: "yüklenmedi" in self.window.profile.text())
        self.assertNotIn("Karta gönderildi", self.profiles.verdict.text())
        self.window.connection.toggle.click()
        self.wait(lambda: not self.window.safe.isEnabled())
        self.assertFalse(self.profiles.send.isEnabled())

    def test_window_stays_open_with_unsaved_changes(self):
        self.profiles.model.apply(lambda: self.profiles.model.doc.with_info("name", "Other"))
        self.profiles._ask = lambda question: False
        self.assertFalse(self.window.close())
        self.profiles._ask = lambda question: True
        self.assertTrue(self.window.close())

    def test_sizes_are_kept(self):
        settings = QSettings(str(self.folder / "gui.ini"), QSettings.Format.IniFormat)
        self.window.remember_sizes(settings)
        self.profiles.signals.table.setColumnWidth(NAME, 260)
        self.window.close()
        window: MainWindow = self.make_window()
        self.addCleanup(window.close)
        window.remember_sizes(settings)
        self.assertEqual(window.profiles.signals.table.columnWidth(NAME), 260)


if __name__ == "__main__":
    unittest.main()
