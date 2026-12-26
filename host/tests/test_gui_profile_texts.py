import re
import unittest

import gui_case  # noqa: F401  skips without PySide6

from minihil.config import ConfigError, Issue
from minihil_gui.issue_text import issue_text, onboard_text, place
from minihil_gui.pins import best_pin, pin_choices
from minihil_gui.signal_kinds import KINDS, default_limits, new_fields, new_name, with_fields, with_front_end, with_unit
from test_config import HARDWARE, plan_of

GPIO = {"type": "gpio_out", "pin": "PD8", "initial": "low"}
DAC = {"type": "dac_out", "pin": "PA4", "initial": 1.0}
ADC = {"type": "adc_in", "pin": "PC1"}
PWM = {"type": "pwm_out", "pin": "PE9", "initial": 100}
FREQ = {"type": "freq_in", "pin": "PB11"}
POINTS = [[0, 0.5], [100, 2.5]]
_ENGLISH = re.compile(r"\b(the|is|not|which|expected|should|uses|used|at|with|input|got|pins|unknown|missing)\b", re.I)


def issues_of(signals: dict, **top) -> list[Issue]:
    try:
        return list(plan_of(signals, **top).notes)
    except ConfigError as error:
        return list(error.issues)


class IssueTextTests(unittest.TestCase):
    def test_problems_have_turkish_texts(self):
        for signals, name, expected in (
            ({"X": {**GPIO, "pin": "PC14"}}, "X", None),
            ({"X": {**GPIO, "pin": "PH9"}}, "X", "stm32f407_disco kartında PH9 pini yok"),
            ({"X": {**GPIO, "pin": "PA13"}}, "X", "PA13 firmware'in kendi kullandığı bir pin"),
            ({"X": {**DAC, "pin": "PD8"}}, "X", "PD8, analog çıkış olamaz"),
            ({"X": {**GPIO, "pin": "PA2"}}, "X", "PA2, UART firmware'inde bilgisayar bağlantısıdır: "
                                                 "o firmware bu profili reddeder"),
            ({"X": {**GPIO, "pin": "PA11"}}, "X", None),
            ({"X": {**GPIO, "pin": "PA11", "force": True}}, "X", None),
            ({"X": DAC}, "X", "PA4 kartta ses çipine de bağlı"),
            ({"X": GPIO, "Y": GPIO}, "Y", "PD8 zaten X tarafından kullanılıyor"),
            ({"X": {**FREQ, "pin": "PA0"}, "Y": {**FREQ, "pin": "PA1"}}, "Y",
             "PA1 için gereken TIM5 sayacını X kullanıyor"),
            ({"X": PWM, "Y": {**PWM, "pin": "PE11"}}, "Y", "X ile aynı sayaçta (TIM1): ikisinin frekansı hep aynı olur"),
            ({"X": PWM, "Y": {**PWM, "pin": "PE11", "initial": 50}}, "Y",
             "50 Hz olamaz: aynı sayacı (TIM1) X 100 Hz'de çalıştırıyor"),
            ({"X": {**GPIO, "front_end": "none"}}, "X", "none adında bir ön devre yok"),
            ({"X": {**ADC, "front_end": "sw"}}, "X", "sw bir anahtar, bu sinyal kazançlı bir ön devre ister"),
            ({"X": {**GPIO, "front_end": "amp"}}, "X", "amp bir kazanç devresi, bu sinyal anahtar ister"),
            ({"X": {**GPIO, "front_end": "sw"}}, "X", "anahtarın arkasında başlangıç açık veya kapalı olmalı"),
            ({"X": {**GPIO, "initial": "open"}}, "X", "ön devresiz çıkışta başlangıç low veya high olmalı"),
            ({"X": {**ADC, "unit": "%", "points": [[0, 0.5], [100, 4]]}}, "X",
             "ADC en çok 3 V ölçebilir, noktalar bunun üstüne çıkıyor"),
            ({"X": {**DAC, "limits_v": [0.2, 4]}}, "X", "DAC, ECU'da en çok 0 … 3 V verebilir"),
            ({"X": {**DAC, "limits_v": [0, 2.5]}}, "X", "DAC çıkışı yalnız 0.2 … 2.8 V arasında doğrudur"),
            ({"X": {**PWM, "limits_hz": [0.5, 100]}}, "X", "kart yalnız 1 … 100000 Hz üretebilir"),
            ({"X": {**DAC, "unit": "%", "initial": 0, "points": [[0, 0.5], [100, 2.9]]}}, "X",
             "100 % = 2.9 V, sınırların (0.2 … 2.8 V) dışında"),
            ({"X": {**DAC, "initial": 2.9}}, "X", "2.9 V, sınırların (0.2 … 2.8 V) dışında"),
            ({"X": {**PWM, "limits_hz": [10, 50]}}, "X", "100 Hz, sınırların (10 … 50 Hz) dışında"),
            ({"X": {**DAC, "unit": "%", "initial": 101, "points": POINTS}}, "X",
             "101, dönüşüm noktalarının (0 … 100) dışında"),
            ({"X": {**ADC, "unit": "%", "points": POINTS[:1]}}, "X", "en az iki dönüşüm noktası gerekir"),
            ({"X": {**ADC, "unit": "%", "points": POINTS[::-1]}}, "X",
             "ilk sütundaki değerler yukarıdan aşağı artmalı"),
            ({"X": {**ADC, "unit": "%", "points": [[0, 1], [50, 2], [100, 1.5]]}}, "X",
             "ikinci sütun ya hep artmalı ya hep azalmalı"),
            ({"X": {**DAC, "limits_v": [2, 1]}}, "X", "alt sınır üst sınırdan küçük olmalı"),
            ({"X": {**ADC, "unit": "%"}}, "X", "% birimi için dönüşüm noktaları eksik"),
            ({"X": {**ADC, "points": POINTS}}, "X", "dönüşüm noktaları var ama birim hâlâ V"),
            ({}, "", "hiç sinyal yok, soldaki şeritten ekle"),
            ({"X": {"pin": "PD8"}}, "X", "tip eksik"),
            ({"X": {**GPIO, "type": "relay"}}, "X", "relay diye bir tip yok"),
            ({"X": {**GPIO, "inital": 1}}, "X", "inital: bilinmeyen alan"),
            ({"X": {"type": "gpio_out", "pin": "PD8"}}, "X", "initial: eksik"),
            ({"X": {**GPIO, "pin": "pd8"}}, "X", "pin: 'pd8' geçerli değil"),
            ({"X": {**GPIO, "drive": "weak"}}, "X", None),
            ({"X": {**ADC, "samples": 0}}, "X", "samples: 0 olamaz, en az 1 olmalı"),
            ({"X": {**ADC, "samples": 300}}, "X", "samples: 300 olamaz, en çok 255 olmalı"),
            ({"X": {**DAC, "initial": "1"}}, "X", "initial: '1' bir sayı değil"),
            ({"x": GPIO}, "x", "ad: 'x' geçerli değil"),
        ):
            with self.subTest(signals=signals):
                texts = [issue_text(issue) for issue in issues_of(signals) if place(issue)[1] == name]
                self.assertTrue(texts)
                if expected:
                    self.assertIn(expected, texts)
                for text in texts:
                    self.assertNotRegex(text, _ENGLISH)

    def test_problems_of_front_ends_and_other_parts(self):
        for top, where, expected in (
            ({"front_ends": {"f": {"gain": 2.0}}}, ("front_ends", "f"), "hiçbir sinyal kullanmıyor"),
            ({"front_ends": {"f": {}}}, ("front_ends", "f"), "ya kazanç ya anahtar verilmeli"),
            ({"front_ends": {"f": {"gain": 0}}}, ("front_ends", "f"), "gain: 0 olamaz, 0'dan büyük olmalı"),
            ({"unmapped": [{"pins": ["X"], "reason": "r"}]}, ("", ""), "hem sinyallerde hem bağlanmayan pinlerde: X"),
        ):
            with self.subTest(top=top):
                found = [(place(issue), issue_text(issue)) for issue in issues_of({"X": GPIO}, **top)]
                self.assertIn((where, expected), found)

    def test_every_warned_pin_says_what_is_on_it(self):
        for name, pin in HARDWARE.pins.items():
            if pin.level in ("warn", "avoid"):
                with self.subTest(pin=name):
                    self.assertNotIn("başka bir parçaya", onboard_text(pin.onboard))

    def test_unknown_message_stays_as_it_is(self):
        self.assertEqual(issue_text(Issue("error", "file", "something new")), "something new")


class PinTests(unittest.TestCase):
    def test_only_pins_that_can_do_it(self):
        names = [choice.name for choice in pin_choices("NEW", "dac_out", {}, HARDWARE)]
        self.assertEqual(names, ["PA4", "PA5"])
        for kind in KINDS:
            offered = {choice.name for choice in pin_choices("NEW", kind, {}, HARDWARE)}
            self.assertTrue(offered)
            self.assertFalse(offered & {"PA11", "PA12", "PA13", "PA14"})  # reserved or not usable

    def test_every_free_pin_is_accepted_by_the_check(self):
        signals = {"X": PWM, "F": FREQ, "G": GPIO, "A": ADC}
        for kind in KINDS:
            for choice in pin_choices("NEW", kind, signals, HARDWARE):
                new = new_fields(kind, choice.name, HARDWARE)
                if kind == "pwm_out":
                    new["initial"] = 100  # as X, for its timer
                errors = [i for i in issues_of({**signals, "NEW": new}) if i.severity == "error"]
                with self.subTest(kind=kind, pin=choice.name):
                    self.assertEqual(choice.free, not errors, errors)
                    warned = any(i.severity == "warning" for i in issues_of({**signals, "NEW": new})
                                 if place(i)[1] == "NEW")
                    self.assertEqual(choice.warning, choice.free and warned)

    def test_used_pins_come_last_and_say_by_whom(self):
        choices = {choice.name: choice for choice in pin_choices("NEW", "pwm_out", {"X": PWM, "F": GPIO}, HARDWARE)}
        self.assertFalse(choices["PE9"].free)
        self.assertIn("X kullanıyor", choices["PE9"].text)
        self.assertIn("X ile aynı frekans", choices["PE11"].text)
        free = [choice.free for choice in choices.values()]
        self.assertEqual(free, sorted(free, reverse=True))
        own = {choice.name: choice for choice in pin_choices("X", "pwm_out", {"X": PWM}, HARDWARE)}
        self.assertTrue(own["PE9"].free)

    def test_new_signals_take_the_least_useful_pin_first(self):
        signals = {}
        for _ in range(12):
            for kind in KINDS:
                name = new_name(kind, signals)
                if pin := best_pin(pin_choices(name, kind, signals, HARDWARE), HARDWARE):
                    signals[name] = new_fields(kind, pin, HARDWARE)
        self.assertGreater(len(signals), 40)
        self.assertEqual([i for i in issues_of(signals) if i.severity == "error"], [])
        self.assertNotIn(best_pin(pin_choices("A", "adc_in", {}, HARDWARE), HARDWARE), ("PA2", "PA3"))


class FieldTests(unittest.TestCase):
    def test_defaults_leave_the_file(self):
        self.assertEqual(with_fields({**ADC, "samples": 64}, {"samples": 16}), ADC)
        self.assertEqual(with_fields(ADC, {"samples": 64}), {**ADC, "samples": 64})
        self.assertEqual(with_fields({**ADC, "front_end": "a"}, {"front_end": None}), ADC)

    def test_switch_keeps_the_state(self):
        closed = with_front_end({**GPIO, "initial": "high"}, "sw")
        self.assertEqual(closed, {**GPIO, "front_end": "sw", "initial": "closed"})
        self.assertEqual(with_front_end(closed, None), {**GPIO, "initial": "high"})

    def test_new_unit_gets_points_that_are_valid(self):
        front_ends = {"amp": {"gain": 2.0}}
        for fields in (DAC, {**DAC, "front_end": "amp", "limits_v": [0.4, 5]}, ADC, PWM, FREQ,
                       {**PWM, "limits_hz": [10, 5000]}, {**PWM, "initial": 0}):
            with self.subTest(fields=fields):
                changed = with_unit(fields, "%", front_ends, HARDWARE)
                self.assertEqual((changed["unit"], len(changed["points"])), ("%", 2))
                self.assertEqual([i for i in issues_of({"X": changed}) if i.severity == "error"], [])
                back = with_unit(changed, "", front_ends, HARDWARE)
                self.assertEqual({**back, "initial": 0}, {**fields, "initial": 0})
                if "initial" in fields:
                    self.assertAlmostEqual(back["initial"], fields["initial"], places=5)

    def test_unit_with_another_name_keeps_the_points(self):
        fields = {**ADC, "unit": "%", "points": POINTS}
        self.assertEqual(with_unit(fields, "bar", {}, HARDWARE), {**fields, "unit": "bar"})

    def test_limits_follow_the_gain(self):
        front_ends = {"amp": {"gain": 2.0}, "bad": {"gain": "x"}}
        self.assertEqual(default_limits(DAC, front_ends, HARDWARE), (0.2, 2.8))
        self.assertEqual(default_limits({**DAC, "front_end": "amp"}, front_ends, HARDWARE), (0.4, 5.6))
        self.assertEqual(default_limits({**DAC, "front_end": "bad"}, front_ends, HARDWARE), (0.2, 2.8))
        self.assertIsNone(default_limits(DAC, front_ends, None))


if __name__ == "__main__":
    unittest.main()
