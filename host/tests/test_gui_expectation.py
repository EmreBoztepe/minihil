import unittest

from gui_case import GuiCase  # noqa: F401  (skips without PySide6, like the package needs it)

from minihil.config.testcase import case_plan, targets
from minihil_gui.expectation import FORMS, converted, parse, text_of
from test_testcase import LOOPBACK_TESTS

INPUTS = {target.name: target for target in targets(case_plan(LOOPBACK_TESTS / "x.yaml", "loopback"), False)}
VOLT, HERTZ, PERCENT = INPUTS["DAC1_SENSE"], INPUTS["PWM_SENSE"], INPUTS["PWM_SENSE.duty"]


class ExpectationTests(unittest.TestCase):
    def test_accepted_texts(self):
        for text, target, expected in (
                ("1.0 ± 0.03", VOLT, {"value": 1, "tolerance": 0.03}),
                ("1,5V+-0,03 V", VOLT, {"value": 1.5, "tolerance": 0.03}),
                ("-1 +/- .5 v", VOLT, {"value": -1, "tolerance": 0.5}),
                ("2 ± 1 %", VOLT, {"value": 2, "tolerance_pct": 1}), ("2 ± %1", VOLT, {"value": 2, "tolerance_pct": 1}),
                ("> 2.5", VOLT, {"min": 2.5}), (">=2.5 V", VOLT, {"min": 2.5}), ("< -1", VOLT, {"max": -1}),
                ("0.5 … 1.2", VOLT, {"min": 0.5, "max": 1.2}), ("0.5..1.2 V", VOLT, {"min": 0.5, "max": 1.2}),
                ("1...2", VOLT, {"min": 1, "max": 2}), ("-2 - -1", VOLT, {"min": -2, "max": -1}),
                ("40 ± 1", PERCENT, {"value": 40, "tolerance": 1}),
                ("40 % ± 1 Puan", PERCENT, {"value": 40, "tolerance": 1}),
                ("40 ± 1 % bağıl", PERCENT, {"value": 40, "tolerance_pct": 1}),
                ("1e3 ± 5 Hz", HERTZ, {"value": 1000, "tolerance": 5}), ("Sinyal yok", HERTZ, "no_signal"),
                ("3", VOLT, {"value": 3, "tolerance": 0.05})):
            with self.subTest(text=text):
                self.assertEqual(parse(text, target), expected)

    def test_a_number_alone_keeps_the_tolerance(self):
        self.assertEqual(parse("3", VOLT, {"value": 1, "tolerance_pct": 2}), {"value": 3, "tolerance_pct": 2})
        self.assertEqual(parse("3", VOLT, {"min": 1}), {"value": 3, "tolerance": 0.05})
        self.assertEqual(parse("3", HERTZ, "no_signal"), {"value": 3, "tolerance": 1})

    def test_refused_texts(self):
        for text, target in (("", VOLT), ("abc", VOLT), ("1 ±", VOLT), ("1 ± 0", VOLT), ("1 ± -1", VOLT),
                             ("0 ± 1 %", VOLT), ("2 … 1", VOLT), ("1 ± 30 mV", VOLT), ("1000 mV", VOLT),
                             ("1 ± 1 puan", VOLT), ("1 -2", VOLT),
                             ("sinyal yok", VOLT), ("1.2.3", VOLT), ("40 ± 1 %", PERCENT), ("40 ± %1", PERCENT)):
            with self.subTest(text=text), self.assertRaises(ValueError):
                parse(text, target)

    def test_shown_text_is_read_back_unchanged(self):
        for target in (VOLT, HERTZ, PERCENT):
            for start in ({"value": 1.23456789012, "tolerance": 0.1}, {"min": -3.5, "max": 1e-7}):
                for form in FORMS:
                    value = converted(start, form, target)
                    with self.subTest(text=text_of(value, target)):
                        self.assertEqual(parse(text_of(value, target), target), value)
        self.assertEqual(text_of({"value": 1}, VOLT), "")


if __name__ == "__main__":
    unittest.main()
