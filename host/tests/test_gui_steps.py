from pathlib import Path
import unittest

from gui_case import GuiCase

from PySide6.QtCore import QPoint, Qt
from PySide6.QtTest import QTest
from PySide6.QtWidgets import QComboBox, QLabel

from minihil.config import check_case
from minihil_gui.steps_editor import ACTION, HANDLE, SIGNAL, TOLERANCE, VALUE, StepsEditor
from minihil_gui.widgets import NumberBox
from test_testcase import LOOPBACK_TESTS, SHIPPED_TESTS

PATH = LOOPBACK_TESTS / "not_written.yaml"
TEXT = """# keep this comment
format: 0
test: {id: t, name: T, profile: loopback}
steps:
  - set: {DAC1_OUT: 1.5}   # volts
  - wait: 10 ms
  - name: Both
    expect:
      PWM_SENSE: {value: 1000, tolerance_pct: 1}
      PWM_SENSE.duty: {value: 25, tolerance: 2}
    timeout: 500 ms
teardown:
  - set: {GPIO_OUT: low}
"""


class StepsEditorTests(GuiCase):
    def setUp(self) -> None:
        self.start(TEXT)

    def start(self, text: str, path: Path = PATH) -> None:
        self.editor = StepsEditor()
        self.addCleanup(self.editor.deleteLater)
        self.edits = []
        self.editor.edited.connect(self.edits.append)
        self.editor.resize(800, 700)
        self.editor.show()
        self.editor.show_text(text, path)

    def steps(self, phase: str = "steps") -> list:
        self.app.processEvents()  # the table is filled again after the event
        self.assertEqual(self.edits[-1] if self.edits else TEXT, self.editor.case.text)
        return self.editor.case.phases[phase]

    def row(self, index: int, number: int = 0, phase: str = "steps") -> int:
        self.app.processEvents()
        return [row for row, entry in enumerate(self.editor.rows) if entry and (entry.phase, entry.index) == (phase, index)][number]

    def widget(self, index: int, column: int, number: int = 0, phase: str = "steps"):
        return self.editor.table.cellWidget(self.row(index, number, phase), column)

    def select(self, index: int, number: int = 0, phase: str = "steps") -> None:
        self.editor.table.selectRow(self.row(index, number, phase))

    def type(self, box: NumberBox, text: str) -> None:
        box.setFocus()
        box.selectAll()
        QTest.keyClicks(box, text)
        QTest.keyClick(box, Qt.Key.Key_Return)

    def choose(self, combo: QComboBox, data: object) -> None:
        index = combo.findData(data)
        self.assertGreaterEqual(index, 0, data)
        combo.setCurrentIndex(index)
        combo.activated.emit(index)

    def click(self, button) -> None:
        self.assertTrue(button.isEnabled(), button.text())
        QTest.mouseClick(button, Qt.MouseButton.LeftButton)

    def number(self, number: int) -> int:
        """Table row of the step with this number on the screen."""
        self.app.processEvents()
        return [row for row, entry in enumerate(self.editor.rows) if entry][number - 1]

    def current(self) -> int:
        self.app.processEvents()
        return sum(entry is not None for entry in self.editor.rows[: self.editor.table.currentRow() + 1])

    def drag(self, number: int, to: int, below: bool) -> None:
        """Numbers as on the screen."""
        table = self.editor.table
        handle, row = table.cellWidget(self.number(number), HANDLE), self.number(to)
        y = table.rowViewportPosition(row) + (table.rowHeight(row) - 3 if below else 3)
        start, end = QPoint(8, 20), handle.mapFromGlobal(table.viewport().mapToGlobal(QPoint(8, y)))
        QTest.mousePress(handle, Qt.MouseButton.LeftButton, pos=start)
        QTest.mouseMove(handle, end)
        QTest.mouseRelease(handle, Qt.MouseButton.LeftButton, pos=end)

    # ---- Showing ----

    def test_every_shipped_test_can_be_shown(self):
        for path in SHIPPED_TESTS:
            text = path.read_text(encoding="utf-8")
            self.start(text, path)
            with self.subTest(path=path.name):
                self.assertTrue(all(entry is None or entry.kind for entry in self.editor.rows))
                self.assertEqual((self.editor.message.text(), self.edits), ("", []))
                self.assertEqual(self.editor.case.text, text)

    def test_cells(self):
        self.assertEqual(self.widget(0, SIGNAL).currentText(), "DAC1_OUT (PA4)")
        self.assertEqual(self.widget(0, VALUE).text(), "1.5 V")
        self.assertEqual(self.widget(1, VALUE).text(), "10 ms")
        self.assertEqual([self.widget(2, SIGNAL, n).currentText() for n in (0, 1)],
                         ["PWM_SENSE frekans (PB11)", "PWM_SENSE duty (PB11)"])
        self.assertEqual([self.widget(2, TOLERANCE, n).text() for n in (0, 1)], ["± 1 %", "± 2 puan"])
        self.assertIn("500 ms", self.widget(2, ACTION).text())
        rows = [row for row, entry in enumerate(self.editor.rows) if entry]
        self.assertEqual([self.editor.table.cellWidget(row, HANDLE).text().split()[-1] for row in rows],
                         ["1", "2", "3", "4", "5"])
        self.assertEqual([self.editor.table.cellWidget(row, ACTION).text().split("<")[0] for row in rows],
                         ["Output", "Wait", "Input", "Input", "Output"])
        shown = [self.editor.table.item(row, 0).text().strip() for row, entry in enumerate(self.editor.rows) if not entry]
        self.assertEqual(shown, ["TEST ADIMLARI", "BİTİŞ (test hata alsa da çalışır)"])  # and not "Both"

    def test_only_signals_that_fit_are_offered(self):
        def offered(combo):
            return [combo.itemData(i) for i in range(combo.count())]
        self.assertEqual(offered(self.widget(0, SIGNAL)), ["DAC1_OUT", "DAC2_OUT", "GPIO_OUT", "PWM_OUT", "PWM_OUT.duty"])
        self.assertEqual(offered(self.widget(2, SIGNAL)), ["DAC1_SENSE", "DAC2_SENSE", "GPIO_SENSE", "PWM_SENSE",
                                                            "PWM_SENSE.duty"])

    # ---- Values ----

    def test_typed_values_change_only_themselves(self):
        self.type(self.widget(0, VALUE), "2,25")
        self.type(self.widget(1, VALUE), "1500")
        self.type(self.widget(2, VALUE), "2000")
        self.type(self.widget(2, TOLERANCE, 1), "3")
        self.steps()
        self.assertEqual(self.edits[-1], TEXT.replace("1.5}", "2.25}").replace("10 ms", "1.5 s").replace(
            "value: 1000", "value: 2000").replace("tolerance: 2", "tolerance: 3"))

    def test_a_half_typed_value_is_taken_by_the_next_button(self):
        box = self.widget(0, VALUE)
        self.select(0)
        box.setFocus()
        box.selectAll()
        QTest.keyClicks(box, "2")
        self.assertEqual(self.edits, [])
        self.editor.insert("wait")
        self.assertEqual(self.steps()[:2], [{"set": {"DAC1_OUT": 2}}, {"wait": "100 ms"}])

    def test_change_the_signal(self):
        self.choose(self.widget(0, SIGNAL), "GPIO_OUT")
        self.assertEqual(self.steps()[0], {"set": {"GPIO_OUT": "low"}})
        self.choose(self.widget(0, VALUE), "high")
        self.assertEqual(self.steps()[0], {"set": {"GPIO_OUT": "high"}})
        self.assertIn("# volts", self.edits[-1])
        self.choose(self.widget(2, SIGNAL, 0), "DAC1_SENSE")
        self.assertEqual(list(self.steps()[2]["expect"]), ["DAC1_SENSE", "PWM_SENSE.duty"])

    def test_forms_of_an_expectation(self):
        for form, expected in ((("min", "max"), {"min": 990, "max": 1010}), (("min",), {"min": 990}),
                               (("max",), {"max": 991}), (("no_signal",), "no_signal"),
                               (("value", "tolerance_pct"), None), (("value", "tolerance"), None)):
            self.select(2)
            self.choose(self.editor.form, " ".join(form))
            value = self.steps()[2]["expect"]["PWM_SENSE"]
            if expected is not None:
                self.assertEqual(value, expected)
            check_case(PATH, self.edits[-1])  # valid in every form

    def test_input_without_a_check(self):
        self.select(2, 1)
        self.choose(self.editor.form, "measure")  # one of two signals: a step of its own, in the same place
        self.assertEqual(self.steps()[2:], [
            {"name": "Both", "expect": {"PWM_SENSE": {"value": 1000, "tolerance_pct": 1}}, "timeout": "500 ms"},
            {"measure": ["PWM_SENSE.duty"]}])
        self.assertEqual(self.current(), 4)
        self.assertFalse(self.editor.timeout.isEnabled())
        self.choose(self.widget(3, SIGNAL), "GPIO_SENSE")
        self.steps()
        self.choose(self.editor.form, "word")
        self.assertEqual(self.steps()[3], {"expect": {"GPIO_SENSE": "low"}})
        self.choose(self.editor.form, "measure")
        self.assertEqual(self.steps()[3], {"measure": ["GPIO_SENSE"]})
        self.select(2)
        self.choose(self.editor.form, "measure")
        self.assertEqual(self.steps()[2], {"name": "Both", "measure": ["PWM_SENSE"]})
        check_case(PATH, self.edits[-1])

    def test_timeout_of_one_row(self):
        self.select(2, 1)
        self.type(self.editor.timeout, "2000")
        self.assertEqual([step.get("timeout") for step in self.steps()[2:]], ["500 ms", "2 s"])
        self.type(self.editor.timeout, "0")
        self.assertEqual([step.get("timeout") for step in self.steps()[2:]], ["500 ms", None])

    def test_signal_that_the_same_step_already_has(self):
        self.choose(self.widget(2, SIGNAL, 1), "PWM_SENSE")
        self.assertEqual([list(step["expect"]) for step in self.steps()[2:]], [["PWM_SENSE"], ["PWM_SENSE"]])
        check_case(PATH, self.edits[-1])

    def test_problems_name_the_row(self):
        for text, expected in (("error: t.yaml: steps[3].expect.PWM_SENSE.duty.min: bad", "Adım 4 (PWM_SENSE.duty): bad"),
                               ("t.yaml: steps[3].expect.PWM_SENSE.min: bad", "Adım 3 (PWM_SENSE): bad"),
                               ("t.yaml: steps[2].wait: bad", "Adım 2: bad"),
                               ("t.yaml: teardown[1].set.GPIO_OUT: bad", "Adım 5 (GPIO_OUT): bad"),
                               ("t.yaml: steps[9].wait: bad", "steps[9].wait: bad"), ("test.id: bad", "test.id: bad")):
            with self.subTest(text=text):
                self.assertTrue(self.editor.locate(text).endswith(expected), self.editor.locate(text))

    def test_name_and_profile_of_the_test(self):
        self.editor.title.setText("Yeni ad")
        self.editor.title.editingFinished.emit()
        self.assertEqual(self.editor.case.info["name"], "Yeni ad")
        self.choose(self.editor.profile, "vehicle_ecu")
        self.steps()
        self.assertEqual(self.editor.case.info["profile"], "vehicle_ecu")
        self.assertIn("DAC1_OUT (geçersiz)", self.widget(0, SIGNAL).placeholderText())
        self.assertGreater(self.widget(0, SIGNAL).count(), 0)

    # ---- Steps ----

    def test_add_below_the_selected_step(self):
        self.select(0)
        for kind in ("wait", "set", "expect"):
            self.click(self.editor.add[kind])
            self.app.processEvents()
        steps = self.steps()
        self.assertEqual([next(iter(step)) for step in steps[:4]], ["set", "wait", "set", "expect"])
        self.assertEqual(self.current(), 4)
        check_case(PATH, self.edits[-1])
        self.assertIn("# keep this comment", self.edits[-1])

    def test_build_a_test_from_nothing(self):
        self.start("format: 0\ntest: {id: t, name: T, profile: loopback}\nsteps: []\n")
        self.click(self.editor.add["set"])
        self.app.processEvents()
        self.type(self.widget(0, VALUE), "1.8")
        self.click(self.editor.add["wait"])
        self.app.processEvents()
        self.click(self.editor.add["expect"])
        self.app.processEvents()
        self.type(self.widget(2, VALUE), "1.8")
        self.assertEqual(self.steps(), [{"set": {"DAC1_OUT": 1.8}}, {"wait": "100 ms"},
                                        {"expect": {"DAC1_SENSE": {"value": 1.8, "tolerance": 0.05}}}])
        check_case(PATH, self.edits[-1])

    def test_add_and_remove_inside_a_step_with_several_signals(self):
        self.select(2, 0)
        self.click(self.editor.add["wait"])
        self.assertEqual([list(step.get("expect", step)) for step in self.steps()[2:]],
                         [["PWM_SENSE"], ["wait"], ["PWM_SENSE.duty"]])
        self.assertEqual(self.steps()[4]["timeout"], "500 ms")
        self.start(TEXT)
        self.select(2, 0)
        self.click(self.editor.remove)
        self.assertEqual(list(self.steps()[2]["expect"]), ["PWM_SENSE.duty"])
        self.assertEqual(self.current(), 3)
        self.click(self.editor.remove)
        self.assertEqual((len(self.steps()), self.current()), (2, 2))

    def test_move_with_the_buttons(self):
        first, second = self.steps()[:2]
        self.select(0)
        self.assertFalse(self.editor.up.isEnabled())
        self.click(self.editor.down)
        self.assertEqual(self.steps()[:2], [second, first])
        self.assertEqual(len(self.steps()), 3)  # nothing split yet
        self.click(self.editor.down)  # between the two signals
        self.assertEqual([next(iter(s.get("expect") or s.get("set") or s)) for s in self.steps()],
                         ["wait", "PWM_SENSE", "DAC1_OUT", "PWM_SENSE.duty"])
        self.assertEqual(self.current(), 3)
        self.click(self.editor.down)
        self.assertEqual(self.steps()[3], first)
        self.assertFalse(self.editor.down.isEnabled())
        check_case(PATH, self.edits[-1])

    def test_drag(self):
        first, second, third = self.steps()
        self.drag(1, 2, below=True)
        self.assertEqual(self.steps(), [second, first, third])
        self.assertIn("  # volts", self.edits[-1])
        self.drag(4, 1, below=False)  # one of the two signals, the other one stays
        self.assertEqual([next(iter(s.get("expect") or s.get("set") or s)) for s in self.steps()],
                         ["PWM_SENSE.duty", "wait", "DAC1_OUT", "PWM_SENSE"])
        self.drag(2, 2, below=True)  # where it was
        self.assertEqual(len(self.edits), 2)
        self.drag(3, 5, below=True)  # below the step of the teardown
        self.assertEqual(self.steps("teardown"), [{"set": {"GPIO_OUT": "low"}}, first])
        self.assertEqual((len(self.steps()), self.current()), (3, 5))
        self.assertTrue(self.editor._line.isHidden())

    def test_every_row_of_the_shipped_tests_can_be_moved_anywhere(self):
        for path in SHIPPED_TESTS:
            self.start(path.read_text(encoding="utf-8"), path)
            count = sum(entry is not None for entry in self.editor.rows)
            for number in range(1, count + 1, 3):
                before = sorted((e.kind, e.key) for e in self.editor.rows if e)
                entry = self.editor.rows[self.number(number)]
                rows = self.editor._phase_rows(self.editor.case, "steps")
                target = (number * 7) % len(rows)
                if (entry.phase, entry.position) == ("steps", target):
                    continue
                self.editor.move(entry, "steps", target)
                self.app.processEvents()
                self.assertEqual((self.editor.current.phase, self.editor.current.position), ("steps", target))
                self.assertEqual(sorted((e.kind, e.key) for e in self.editor.rows if e), before)
                self.assertEqual(self.editor.current.key, entry.key)
            check_case(path, self.editor.case.text)

    def test_another_phase(self):
        first = self.steps()[0]
        self.select(0)
        self.choose(self.editor.place, "setup")
        self.assertEqual(self.steps("setup"), [first])
        self.assertEqual((self.current(), self.editor.current.phase), (1, "setup"))

    # ---- Limits ----

    def test_read_only_during_a_run(self):
        self.select(0)
        self.editor.set_read_only(True)
        widgets = [self.widget(0, SIGNAL), self.widget(0, VALUE), self.editor.remove, self.editor.up,
                   self.editor.header, *self.editor.add.values()]
        self.assertFalse(any(widget.isEnabled() for widget in widgets))
        self.editor.set_read_only(False)
        self.assertTrue(self.widget(0, VALUE).isEnabled() and self.editor.remove.isEnabled())

    def test_steps_with_errors_can_be_seen_and_removed(self):
        self.start(TEXT.replace("  - wait: 10 ms\n", "  - 5\n  - {wait: 1 s, set: {A: 1}}\n  - set: {}\n  - wait: soon\n"
                                "  - expect: {DAC1_SENSE: 5, NOWHERE: {min: 1}}\n"))
        for index in (1, 2, 3):
            self.assertIsInstance(self.widget(index, ACTION), QLabel)
            self.assertIn("Hatalı", self.widget(index, ACTION).text())
        self.select(5)
        self.choose(self.editor.form, "value tolerance")
        self.assertEqual(self.steps()[5]["expect"]["DAC1_SENSE"], {"value": 0, "tolerance": 0.05})
        for _ in range(3):
            self.select(1)
            self.click(self.editor.remove)
        self.type(self.widget(1, VALUE), "20")
        self.assertEqual(self.steps()[1], {"wait": "20 ms"})

    def test_text_that_cannot_be_shown(self):
        self.editor.show_text("a: [", PATH)
        self.assertIn("metin düzenleyicide", self.editor.message.text())
        self.assertEqual(self.editor.table.rowCount(), 0)
        self.assertFalse(any(button.isEnabled() for button in self.editor.add.values()))
        self.editor.show_text(TEXT, PATH)
        self.assertEqual((self.editor.message.text(), self.widget(1, VALUE).text()), ("", "10 ms"))

    def test_missing_profile(self):
        self.start(TEXT.replace("loopback", "nowhere"))
        self.assertIn("Profil", self.editor.message.text())
        self.assertFalse(self.editor.add["set"].isEnabled())
        self.assertTrue(self.editor.add["wait"].isEnabled())


if __name__ == "__main__":
    unittest.main()
