from pathlib import Path
from shutil import copy
from tempfile import TemporaryDirectory
import unittest
from unittest.mock import patch

from gui_case import Board, GuiCase, WindowCase

from PySide6.QtCore import QByteArray, QPoint, QSettings, Qt, QTimer
from PySide6.QtGui import QColor, QPalette
from PySide6.QtTest import QTest
from PySide6.QtWidgets import QApplication, QMessageBox

from minihil.config import load_cases
from minihil.protocol import ENABLE_OUTPUTS, RESET_TO_SAFE, SET
from minihil_gui.__main__ import build_window
from minihil_gui.steps_editor import ACTION, EXPECTATION, MEASURED, PARAMETER, RESULT, SIGNAL
from minihil_gui.tests_page import TestRun, TestsPage
from minihil_gui.worker import DeviceWorker
from test_testcase import LOOPBACK_TESTS, ROOT, SHIPPED_TESTS

GOOD = """# keep this comment
format: 0
test: {id: good, name: Good one, profile: loopback}
steps:
  - set: {GPIO_OUT: high}
  - expect: {GPIO_SENSE: high}
teardown:
  - set: {GPIO_OUT: low}
"""
BAD = GOOD.replace("good", "bad").replace("GPIO_SENSE: high", "GPIO_SENSE: low")
LONG = GOOD.replace("good", "long").replace("  - expect", "  - wait: 60 s\n  - expect")


class FolderCase(GuiCase):
    """Test files in a repository of their own, with the profiles and hardware of this one."""

    def make_folder(self, **files: str) -> Path:
        folder = TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        root = Path(folder.name)
        for name in ("hardware", "profiles"):
            (root / name).mkdir()
            for path in (ROOT / name).glob("*.yaml"):
                copy(path, root / name)
        self.reports = root / "reports"
        self.folder = root / "testcases" / "set"
        self.folder.mkdir(parents=True)
        for name, text in files.items():
            self.write(name, text)
        return self.folder

    def write(self, name: str, text: str) -> None:
        (self.folder / f"{name}.yaml").write_text(text, encoding="utf-8", newline="\n")

    def read(self, name: str) -> str:
        return (self.folder / f"{name}.yaml").read_bytes().decode()


def edit(page: TestsPage, text: str) -> None:
    """Any text as the result of an edit, also one that the table would not write."""
    page.steps.show_text(text, page._current.path)
    page.steps.edited.emit(text)


def shown(page: TestsPage) -> str:
    return page.steps.case.text


def results(page: TestsPage) -> list[str]:
    return [page.table.cellWidget(row, 1).text().split(">")[1].split("<")[0] for row in range(page.table.rowCount())]


def names(page: TestsPage) -> list[str]:
    return [page.table.item(row, 0).text() for row in range(page.table.rowCount())]


def cells(page: TestsPage, column: int) -> list[str]:
    """Texts of a column of the steps table, without the headings."""
    steps = page.steps
    return [steps.table.cellWidget(row, column).text()
            for row, entry in enumerate(steps.rows) if entry]


class PageTests(FolderCase):
    def make_page(self, **files: str) -> TestsPage:
        self.page = TestsPage(self.make_folder(**files), self.reports)
        self.questions, self.answer = [], True
        self.page._ask = lambda question: self.questions.append(question) or self.answer
        self.runs = []
        self.page.run_requested.connect(self.runs.append)
        return self.page

    def test_repository_tests_are_listed_at_start(self):
        page = TestsPage()
        self.assertEqual(page.folder, LOOPBACK_TESTS)
        self.assertLessEqual(set(SHIPPED_TESTS), {file.path for file in page.files})

    def test_steps_of_the_selected_test(self):
        page = self.make_page(bad=BAD, good=GOOD)
        page.table.selectRow(1)
        self.assertEqual((page.name.text(), page.steps.title.text()), ("good", "Good one"))
        self.assertEqual(cells(page, ACTION), ["Output:", "Input:", "Output:"])
        table = page.steps.table
        rows = [row for row, entry in enumerate(page.steps.rows) if entry]
        self.assertEqual([table.cellWidget(row, SIGNAL).currentText() for row in rows],
                         ["GPIO_OUT (PE7)", "GPIO_SENSE (PE8)", "GPIO_OUT (PE7)"])
        self.assertEqual([table.cellWidget(row, column).currentText() for row, column in zip(
            rows, (PARAMETER, EXPECTATION, PARAMETER))], ["high", "high", "low"])

    def test_broken_files_are_shown_but_cannot_run(self):
        page = self.make_page(a=GOOD, b=GOOD, c=BAD.replace("GPIO_SENSE", "NOWHERE"), d=BAD)
        page.show_online(True)
        self.assertEqual(names(page), ["good", "b", "c", "bad"])
        self.assertEqual(results(page), ["", "Hatalı", "Hatalı", ""])
        page.table.selectRow(1)
        self.assertIn("a.yaml", page.verdict.text())
        page.table.selectRow(2)
        self.assertIn("NOWHERE", page.verdict.text())
        page.start.click()
        self.assertEqual([case.id for case in self.runs[0].cases], ["good", "bad"])

    def test_empty_folder(self):
        page = self.make_page()
        page.show_online(True)
        self.assertFalse(page.start.isEnabled() or page.steps.add["wait"].isEnabled())
        self.assertIn("yok", page.name.text())

    def test_only_checked_tests_run_and_only_online(self):
        page = self.make_page(bad=BAD, good=GOOD)
        self.assertFalse(page.start.isEnabled())
        page.show_online(True)
        page.table.item(0, 0).setCheckState(Qt.CheckState.Unchecked)
        page.start.click()
        self.assertEqual([case.id for case in self.runs[0].cases], ["good"])
        self.assertEqual(results(page), ["", "Bekliyor"])
        self.assertFalse(page.start.isEnabled() or page.new.isEnabled() or page.delete.isEnabled() or page.open_folder.isEnabled())
        self.assertFalse(page.steps.add["wait"].isEnabled())

    def test_nothing_checked(self):
        page = self.make_page(good=GOOD)
        page.show_online(True)
        page.table.item(0, 0).setCheckState(Qt.CheckState.Unchecked)
        self.assertFalse(page.start.isEnabled())

    def test_edit_check_and_save(self):
        page = self.make_page(good=GOOD)
        edit(page, GOOD.replace("GPIO_SENSE", "NOWHERE"))
        page._checker.timeout.emit()
        self.assertIn("NOWHERE", page.verdict.text())
        self.assertEqual((names(page), self.read("good")), (["good *"], GOOD))
        text = GOOD.replace("Good one", "Şimdi")
        edit(page, text)
        page._checker.timeout.emit()
        self.assertIn("geçerli", page.verdict.text())
        page.save_button.click()
        self.assertEqual((names(page), self.read("good"), page.steps.title.text()), (["good"], text, "Şimdi"))
        self.assertFalse(page.save_button.isEnabled())

    def test_revert(self):
        page = self.make_page(good=GOOD)
        edit(page, GOOD + "# x\n")
        page.revert.click()
        self.assertEqual((shown(page), names(page)), (GOOD, ["good"]))

    def test_drafts_stay_when_another_test_is_selected(self):
        page = self.make_page(bad=BAD, good=GOOD)
        edit(page, GOOD + "# draft\n")
        page.table.selectRow(1)
        self.assertEqual(shown(page), GOOD)
        page.reload()
        page.table.selectRow(0)
        self.assertEqual((shown(page), self.read("bad")), (GOOD + "# draft\n", BAD))

    def test_unsaved_changes_block_the_run(self):
        page = self.make_page(good=GOOD)
        page.show_online(True)
        edit(page, GOOD + "# more\n")
        page.start.click()
        self.assertEqual(self.runs, [])
        self.assertIn("good.yaml", page.message.text())

    def test_file_changed_by_another_program(self):
        page = self.make_page(good=GOOD)
        self.write("good", GOOD + "# other\n")
        page.reload()
        self.assertTrue(shown(page).endswith("# other\n"))
        edit(page, GOOD + "# mine\n")
        self.write("good", GOOD + "# third\n")
        self.answer = False
        page.save_button.click()
        self.assertEqual((len(self.questions), self.read("good")), (1, GOOD + "# third\n"))
        self.answer = True
        page.save_button.click()
        self.assertEqual(self.read("good"), GOOD + "# mine\n")

    def test_overwrite_question_survives_a_reload(self):
        """Coming back to the screen reads the files again; the other program's change must not be lost silently."""
        page = self.make_page(good=GOOD)
        edit(page, GOOD + "# mine\n")
        self.write("good", GOOD + "# other\n")
        page.reload()
        self.answer = False
        page.save_button.click()
        self.assertEqual((len(self.questions), self.read("good")), (1, GOOD + "# other\n"))

    def test_draft_of_a_deleted_file_can_be_saved(self):
        page = self.make_page(good=GOOD)
        edit(page, GOOD + "# mine\n")
        (self.folder / "good.yaml").unlink()
        page.reload()
        page.save_button.click()
        self.assertEqual(self.read("good"), GOOD + "# mine\n")

    def test_new_test(self):
        page = self.make_page(good=GOOD)
        for name in ("a b", "../x", "", "good"):
            page.create(name)
            self.assertTrue(page.message.text(), name)
        self.assertEqual(self.read("good"), GOOD)
        page.create("fresh")
        self.assertEqual((page.message.text(), page.name.text()), ("", "fresh"))
        self.assertIn("geçerli", page.verdict.text())

    def test_delete(self):
        page = self.make_page(bad=BAD, good=GOOD, other=LONG)
        page.table.selectRow(1)
        edit(page, GOOD + "# draft\n")
        with patch("minihil_gui.tests_page._trash", side_effect=lambda path: path.unlink() or True) as trash:
            self.answer = False
            page.delete.click()
            trash.assert_not_called()
            self.answer = True
            page.delete.click()
            self.assertEqual((names(page), page.name.text()), (["bad", "long"], "long"))
            self.assertFalse((self.folder / "good.yaml").exists())
            self.assertIn("good.yaml", self.questions[-1])
            page.delete.click()
            page.delete.click()
        self.assertEqual((names(page), page.delete.isEnabled()), ([], False))

    def test_the_question_window_itself(self):
        """The other tests replace _ask, so this one clicks the real buttons."""
        page = self.make_page(good=GOOD)
        del page._ask
        for answer in ("Hayır", "", "Evet"):  # "": the Escape key
            def click() -> None:
                box = QApplication.activeModalWidget()
                button = next((b for b in box.buttons() if b.text() == answer), None)
                button.click() if button else QTest.keyClick(box, Qt.Key.Key_Escape)
            with patch("minihil_gui.tests_page._trash", side_effect=lambda path: path.unlink() or True):
                QTimer.singleShot(0, click)
                page.delete.click()
            self.assertEqual(names(page), [] if answer == "Evet" else ["good"], answer)

    def test_delete_that_fails_keeps_the_test(self):
        page = self.make_page(good=GOOD)
        with patch("minihil_gui.tests_page._trash", return_value=False):
            page.delete.click()
        self.assertEqual((names(page), self.read("good")), (["good"], GOOD))
        self.assertIn("silinemedi", page.message.text())

    def test_discard_question(self):
        page = self.make_page(good=GOOD)
        self.assertTrue(page.confirm_discard())
        edit(page, GOOD + "# x\n")
        self.answer = False
        self.assertFalse(page.confirm_discard())
        self.assertIn("good.yaml", self.questions[0])



class WorkerRunTests(FolderCase):
    """The worker without its thread."""

    def run_cases(self, board: Board, report_dir: Path | None = None, **files: str) -> None:
        self.board = board
        folder = self.make_folder(**files)
        self.worker = DeviceWorker(lambda *args, **options: board, lambda: [])
        self.done, self.finished, self.closed = [], [], []
        self.worker.test_done.connect(lambda index, result: self.done.append(result))
        self.worker.tests_finished.connect(lambda report, error: self.finished.append((report, error)))
        self.worker.closed.connect(self.closed.append)
        self.worker.open_link("COM7", 921600)
        self.worker.run_tests(TestRun(folder, tuple(load_cases(folder)), report_dir or self.reports))

    def test_without_a_board(self):
        worker = DeviceWorker(lambda *args, **options: Board(), lambda: [])
        finished = []
        worker.tests_finished.connect(lambda report, error: finished.append((report, error)))
        worker.run_tests(TestRun(LOOPBACK_TESTS, (), ROOT))
        self.assertEqual(len(finished), 1)
        self.assertIsNone(finished[0][0])
        self.assertIn("bağlı değil", finished[0][1])

    def test_silent_board_ends_the_run_and_the_link(self):
        with patch("minihil.device._RESPONSE_TIMEOUT", 0.002):
            self.run_cases(Board(), good=GOOD)
            self.assertEqual([str(result.outcome) for result in self.done], ["PASS"])
            self.board.silent = True
            self.worker.run_tests(TestRun(self.folder, tuple(load_cases(self.folder)), self.reports))
        self.assertEqual(str(self.done[-1].outcome), "ERROR")
        self.assertIsNotNone(self.finished[-1][0])  # the report says what happened
        self.assertEqual(len(self.closed), 1)

    def test_report_that_cannot_be_written(self):
        blocker = TemporaryDirectory()
        self.addCleanup(blocker.cleanup)
        file = Path(blocker.name) / "file"
        file.write_text("")
        self.run_cases(Board(), file, good=GOOD)
        self.assertEqual(self.finished[0][0], None)
        self.assertIn("rapor yazılamadı", self.finished[0][1])
        self.assertEqual(self.closed, [])


class WindowRunTests(WindowCase, FolderCase):
    def setUp(self) -> None:
        super().setUp()
        self.tests = self.window.tests
        self.tests._ask = lambda question: True
        self.tests.show_folder(self.make_folder(bad=BAD, good=GOOD))
        self.tests._report_dir = self.reports

    def start(self) -> None:
        self.connect()
        self.tests.start.click()

    def start_long(self) -> None:
        self.write("a_long", LONG)
        self.tests.reload()
        self.start()
        self.wait(lambda: cells(self.tests, RESULT)[:2] == ["NONE", "Koşuyor"])

    def assert_stopped(self) -> None:
        self.wait(lambda: self.tests.run is None)
        self.assertEqual(results(self.tests), ["Durduruldu", "", ""])
        self.assertIn("Durduruldu", self.tests.summary.text())
        self.assertTrue(self.board.safe)
        self.assertEqual(len(self.board.sent(SET)), 1)  # no teardown

    def test_questions_are_readable_on_a_dark_desktop(self):
        self.addCleanup(QApplication.setPalette, QApplication.palette())
        QApplication.setPalette(QPalette(QColor("#1E1E1E")))
        del self.tests._ask
        seen = []
        def answer(box: QMessageBox) -> None:
            box.show()
            seen.append(box.grab().toImage().pixelColor(3, 3).lightness())
            box.close()
        with patch.object(QMessageBox, "exec", answer):
            self.tests._ask("Devam edilsin mi?")
        self.assertGreater(seen[0], 200)  # the text is dark

    def test_run_and_report(self):
        self.start()
        self.assertIn("Test koşuyor", self.window.outputs.text())
        self.assertFalse(self.window.live.load.isEnabled())
        self.wait(lambda: self.tests.run is None)
        self.assertEqual(results(self.tests), ["FAIL", "PASS"])
        self.assertIn("2 test koştu", self.tests.summary.text())
        self.assertEqual(cells(self.tests, RESULT), ["NONE", "PASS", "NONE"])
        steps = self.tests.steps
        self.assertEqual([steps.table.item(row, MEASURED).text().strip() for row, entry in enumerate(steps.rows) if entry],
                         ["", "high", ""])
        page = (self.tests._report / "report.html").read_text(encoding="utf-8")
        self.assertIn("COM7", page)
        self.assertNotIn("Simulated", page)
        self.assertTrue(self.tests.open_report.isEnabled() and self.window.live.load.isEnabled())
        self.wait(lambda: "kapalı" in self.window.outputs.text())
        self.assertTrue(self.board.safe)

    def test_finished_test_shows_its_result_while_others_run(self):
        self.write("z_long", LONG)
        self.tests.reload()
        self.start()
        self.wait(lambda: results(self.tests) == ["FAIL", "PASS", "Koşuyor"])
        self.tests.stop_button.click()
        self.wait(lambda: self.tests.run is None)
        self.assertEqual(results(self.tests), ["FAIL", "PASS", "Durduruldu"])

    def test_stop_button(self):
        self.start_long()
        self.tests.stop_button.click()
        self.assertFalse(self.tests.stop_button.isEnabled())
        self.assert_stopped()
        self.wait(lambda: "kapalı" in self.window.outputs.text())  # still connected
        self.assertTrue(self.tests.start.isEnabled())

    def test_safe_button_stops_the_run(self):
        self.start_long()
        self.window.safe.click()
        self.assert_stopped()

    def test_disconnect_stops_the_run(self):
        self.start_long()
        self.page.toggle.click()
        self.assert_stopped()
        self.wait(lambda: not self.tests.start.isEnabled())
        self.assertTrue(self.board.closed)

    def test_closing_the_window_stops_the_run(self):
        self.start_long()
        self.window.close()
        self.assertTrue(self.board.closed and self.board.safe)
        self.assertEqual(len(self.board.sent(ENABLE_OUTPUTS)), 1)
        self.assertGreaterEqual(len(self.board.sent(RESET_TO_SAFE)), 1)

    def test_window_stays_open_with_unsaved_changes(self):
        self.window.show()
        edit(self.tests, BAD + "# x\n")
        self.tests._ask = lambda question: False
        self.assertFalse(self.window.close())
        self.assertTrue(self.window._thread.isRunning())
        self.tests._ask = lambda question: True


class SizeTests(WindowCase, FolderCase):
    """The panels and columns of the tests screen can be resized and stay so."""

    def open(self, settings: QSettings) -> TestsPage:
        window = self.make_window()
        self.addCleanup(window.close)
        window.remember_sizes(settings)
        window.resize(1800, 900)  # the screen of the tests is so small that no panel could grow
        window.show()
        window._menu.button(2).click()
        self.app.processEvents()
        self.opened = window
        return window.tests

    @staticmethod
    def drag(widget, start: QPoint, by: QPoint) -> None:
        QTest.mousePress(widget, Qt.MouseButton.LeftButton, pos=start)
        QTest.mouseMove(widget, start + by)
        QTest.mouseRelease(widget, Qt.MouseButton.LeftButton, pos=start + by)

    def test_sizes_can_be_dragged_and_are_kept(self):
        path = str(self.make_folder() / "gui.ini")
        page = self.open(QSettings(path, QSettings.Format.IniFormat))
        header = page.steps.table.horizontalHeader()
        self.assertEqual(header.length(), page.steps.table.viewport().width())  # the columns fill the table
        left, bottom, value = page.columns.sizes()[0], page.parts.sizes()[1], header.sectionSize(PARAMETER)
        self.drag(page.columns.handle(1), QPoint(8, 50), QPoint(40, 0))
        self.drag(page.parts.handle(1), QPoint(50, 8), QPoint(0, -60))
        edge = header.sectionViewportPosition(PARAMETER) + value - 1
        self.drag(header.viewport(), QPoint(edge, 10), QPoint(40, 0))
        sizes = page.columns.sizes(), page.parts.sizes(), header.sectionSize(PARAMETER)
        self.assertEqual((sizes[0][0], sizes[1][1], sizes[2]), (left + 40, bottom + 60, value + 40))
        self.opened.close()

        page = self.open(QSettings(path, QSettings.Format.IniFormat))
        header = page.steps.table.horizontalHeader()
        self.assertEqual((page.columns.sizes(), page.parts.sizes(), header.sectionSize(PARAMETER)), sizes)

    def test_unreadable_sizes_are_ignored(self):
        settings = QSettings(str(self.make_folder() / "gui.ini"), QSettings.Format.IniFormat)
        for name, value in (("panels", QByteArray(b"nonsense")), ("step_columns", "text"), ("parts", 5)):
            settings.setValue(f"tests/{name}", value)
        page = self.open(settings)
        self.assertTrue(all(page.columns.sizes()))
        self.assertEqual(page.steps.table.horizontalHeader().length(), page.steps.table.viewport().width())


class DemoRunTests(WindowCase, FolderCase):
    def make_window(self):
        return build_window(demo=True)

    def test_report_says_that_the_board_was_simulated(self):
        tests = self.window.tests
        tests.show_folder(self.make_folder(good=GOOD))
        tests._report_dir = self.reports
        self.connect()
        tests.start.click()
        self.wait(lambda: tests.run is None)
        self.assertEqual(results(tests), ["PASS"])
        for name in ("report.html", "junit.xml"):
            self.assertIn("Simulated board (demo)", (tests._report / name).read_text(encoding="utf-8"))


if __name__ == "__main__":
    unittest.main()
