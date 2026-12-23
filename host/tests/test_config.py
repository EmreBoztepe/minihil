from copy import deepcopy
from pathlib import Path
from tempfile import TemporaryDirectory
import unittest

import yaml

from minihil.config import ConfigError, build_plan, load_plan
from minihil.config.hardware import Hardware
from minihil.config.loader import load_model, parse_model
from minihil.config.profile import Profile
from minihil.config.scaling import AnalogScale, Curve, FrequencyScale
from minihil.protocol import Channel, parse_pin

ROOT = Path(__file__).resolve().parents[2]
HARDWARE_FILE = ROOT / "hardware" / "stm32f407_disco.yaml"
HARDWARE = load_model(HARDWARE_FILE, Hardware)
FRONT_ENDS = {"amp": {"gain": 2.0}, "sw": {"switch": "gnd"}}


def plan_of(signals: dict, **top):
    used = {s.get("front_end") for s in signals.values()}
    data = {"format": 0, "profile": {"id": "t", "name": "T", "hardware": "stm32f407_disco"},
            "front_ends": {name: fe for name, fe in FRONT_ENDS.items() if name in used}, "signals": signals, **top}
    return build_plan(parse_model(data, Profile), HARDWARE)


class ConfigCase(unittest.TestCase):
    def assert_issue(self, severity: str, where: str, message: str, signals: dict, **top) -> None:
        try:
            issues = plan_of(signals, **top).notes
            self.assertNotEqual(severity, "error", f"accepted: {signals}")
        except ConfigError as error:
            issues = error.issues
        found = [str(issue) for issue in issues]
        self.assertTrue(any(i.severity == severity and i.where == where and message in i.message for i in issues),
                        f"no {severity} at {where} with {message!r} in {found}")


class RepositoryFilesTests(unittest.TestCase):
    def test_loopback_channels(self):
        plan = load_plan(ROOT / "profiles" / "loopback.yaml")
        self.assertEqual(plan.channels, [
            Channel.dac_out(0, parse_pin("PA4"), 682), Channel.adc_in(1, parse_pin("PA1"), 64),
            Channel.dac_out(2, parse_pin("PA5"), 682), Channel.adc_in(3, parse_pin("PC1"), 64),
            Channel.gpio_out(4, parse_pin("PE7")), Channel.gpio_in(5, parse_pin("PE8")),
            Channel.pwm_out(6, parse_pin("PE9"), 1000, 25), Channel.freq_in(7, parse_pin("PB11")),
        ])

    def test_vehicle_ecu(self):
        plan = load_plan(ROOT / "profiles" / "vehicle_ecu.yaml")
        self.assertEqual(len(plan.signals), 21)
        self.assertEqual(sum(len(entry.pins) for entry in plan.profile.unmapped), 10)
        scales = {bound.name: bound.scale for bound in plan.signals}
        sensor = scales["SENSOR_ANALOG_INPUT_1"]
        self.assertEqual(sensor.counts(50), round(2.5 / 2 / 3.0 * 4095))
        self.assertAlmostEqual(scales["DIGITAL_OUTPUT_1"].value(4095), 33.0)


class SchemaTests(ConfigCase):
    def test_signal_fields(self):
        gpio = {"type": "gpio_out", "pin": "PD8", "initial": "low"}
        dac = {"type": "dac_out", "pin": "PA4", "initial": 1.0}
        adc = {"type": "adc_in", "pin": "PA1"}
        pwm = {"type": "pwm_out", "pin": "PE9", "initial": 100}
        freq = {"type": "freq_in", "pin": "PB11"}
        for signal, where, message in (
            ({**gpio, "inital": "low"}, "signals.X.inital", "unknown key"),
            ({"type": "gpio_out", "pin": "PD8"}, "signals.X.initial", "missing"),
            ({"pin": "PD8"}, "signals.X", "type is missing"),
            ({**gpio, "type": "relay"}, "signals.X", "unknown type 'relay'"),
            ({**gpio, "pin": "PD16"}, "signals.X.pin", "PD16"),
            ({**gpio, "pin": "pd8"}, "signals.X.pin", "pd8"),
            ({**gpio, "initial": True}, "signals.X.initial", "True"),
            ({**gpio, "drive": "weak"}, "signals.X.drive", "weak"),
            ({**gpio, "force": "yes"}, "signals.X.force", "yes"),
            ({"type": "gpio_in", "pin": "PD8", "pull": "sideways"}, "signals.X.pull", "sideways"),
            ({**dac, "initial": True}, "signals.X.initial", "True"),
            ({**dac, "initial": float("nan")}, "signals.X.initial", "finite"),
            ({**dac, "limits_v": [2.0, 1.0]}, "signals.X.limits_v", "low < high"),
            ({**dac, "unit": "%"}, "signals.X", "needs points"),
            ({**dac, "points": [[0, 0.5], [1, 1]]}, "signals.X", "give the unit"),
            ({**dac, "unit": "%", "points": [[0, 0.5]]}, "signals.X.points", "at least two"),
            ({**dac, "unit": "%", "points": [[0, 0.5], [0, 1]]}, "signals.X.points", "first column"),
            ({**dac, "unit": "%", "points": [[0, 0.5], [1, 1], [2, 0.7]]}, "signals.X.points", "second column"),
            ({**adc, "samples": 0}, "signals.X.samples", "0"),
            ({**adc, "samples": 256}, "signals.X.samples", "256"),
            ({**pwm, "duty": 101}, "signals.X.duty", "101"),
            ({**freq, "periods": 65}, "signals.X.periods", "65"),
            ({**freq, "timeout_ms": 9}, "signals.X.timeout_ms", "9"),
        ):
            with self.subTest(signal=signal):
                self.assert_issue("error", where, message, {"X": signal})

    def test_profile_fields(self):
        good = {"A": {"type": "gpio_in", "pin": "PD8"}}
        self.assert_issue("error", "format", "0", good, format=1)
        self.assert_issue("error", "signals", "at least 1", {})
        self.assert_issue("error", "signals.fan out.[key]", "fan out", {"fan out": good["A"]})
        self.assert_issue("error", "file", "both in signals and unmapped: A", good,
                          unmapped=[{"pins": ["A"], "reason": "r"}])
        for front_end in ({}, {"gain": 2.0, "switch": "gnd"}):
            self.assert_issue("error", "front_ends.f", "either gain or switch", good, front_ends={"f": front_end})
        self.assert_issue("error", "front_ends.f.gain", "greater than 0", good, front_ends={"f": {"gain": 0}})

    def test_every_error_is_reported(self):
        with self.assertRaises(ConfigError) as caught:
            plan_of({"A": {"type": "gpio_in", "pin": "PC0"}, "B": {"type": "dac_out", "pin": "PB0", "initial": 9}})
        self.assertEqual([i.where for i in caught.exception.issues], ["signals.A.pin", "signals.B.pin", "signals.B.initial"])

    def test_hardware_file(self):
        data = yaml.safe_load(HARDWARE_FILE.read_text(encoding="utf-8"))
        for change, message in (
            (lambda d: d["pins"]["PA1"].pop("adc"), "caps and the adc key"),
            (lambda d: d["pins"]["PB12"].update(pwm="TIM3_CH1"), "caps and the pwm key"),
            (lambda d: d["pins"]["PB12"].update(level="warn"), "level needs an onboard"),
            (lambda d: d["timers"]["clock_hz"].pop("TIM9"), "TIM9"),
            (lambda d: d["pins"].update(PZ1=d["pins"]["PB12"]), "PZ1"),
        ):
            broken = deepcopy(data)
            change(broken)
            with self.subTest(message=message), self.assertRaisesRegex(ConfigError, message):
                parse_model(broken, Hardware)

    def test_files(self):
        with TemporaryDirectory() as folder:
            path = Path(folder) / "p.yaml"
            for text, message in (("a: 1\nb: 2\na: 3\n", r"p\.yaml:3: duplicate key 'a'"),
                                  ("a: [1\n", r"p\.yaml:2: "), ("", "file: ")):
                path.write_text(text, encoding="utf-8")
                with self.subTest(text=text), self.assertRaisesRegex(ConfigError, message):
                    load_plan(path)
            with self.assertRaisesRegex(ConfigError, "cannot read"):
                load_plan(Path(folder) / "none.yaml")
            path.write_text((ROOT / "profiles" / "loopback.yaml").read_text(encoding="utf-8"), encoding="utf-8")
            with self.assertRaisesRegex(ConfigError, "stm32f407_disco.yaml: cannot read"):
                load_plan(path)
            self.assertEqual(len(load_plan(path, HARDWARE_FILE.parent).signals), 8)


class PinRuleTests(ConfigCase):
    def test_pins(self):
        for signal, severity, message in (
            ({"type": "gpio_in", "pin": "PH5"}, "error", "stm32f407_disco has no pin PH5"),
            ({"type": "gpio_in", "pin": "PC0"}, "error", "reserved by the firmware"),
            ({"type": "adc_in", "pin": "PB12"}, "error", "pins that can: PA0"),
            ({"type": "dac_out", "pin": "PB0", "initial": 1}, "error", "pins that can: PA4, PA5"),
            ({"type": "gpio_in", "pin": "PE0"}, "error", "avoid PE0"),
            ({"type": "gpio_in", "pin": "PE0", "force": True}, "warning", "shared on the board"),
            ({"type": "gpio_in", "pin": "PB2"}, "warning", "shared on the board"),
            ({"type": "gpio_in", "pin": "PA10"}, "info", "CN5 ID pin"),
            ({"type": "adc_in", "pin": "PA2"}, "warning", "UART firmware build"),
            ({"type": "gpio_in", "pin": "PA9"}, "warning", "USB firmware build"),
        ):
            with self.subTest(signal=signal):
                self.assert_issue(severity, "signals.X.pin", message, {"X": signal})

    def test_pin_used_twice(self):
        self.assert_issue("error", "signals.B.pin", "already used by A",
                          {"A": {"type": "gpio_in", "pin": "PD8"}, "B": {"type": "gpio_in", "pin": "PD8"}})

    def test_front_ends(self):
        for signal, key, message in (
            ({"type": "adc_in", "pin": "PA1", "front_end": "nope"}, "front_end", "has no 'nope'"),
            ({"type": "adc_in", "pin": "PA1", "front_end": "sw"}, "front_end", "needs a gain"),
            ({"type": "pwm_out", "pin": "PE9", "initial": 0, "front_end": "amp"}, "front_end", "needs a switch"),
            ({"type": "gpio_out", "pin": "PD8", "initial": "low", "front_end": "sw"}, "initial", "open or closed"),
            ({"type": "gpio_out", "pin": "PD8", "initial": "open"}, "initial", "low or high"),
        ):
            with self.subTest(signal=signal):
                self.assert_issue("error", f"signals.X.{key}", message, {"X": signal})
        self.assert_issue("warning", "front_ends.sw", "not used", {"X": {"type": "gpio_in", "pin": "PD8"}},
                          front_ends={"sw": {"switch": "gnd"}})
        closed = plan_of({"X": {"type": "gpio_out", "pin": "PD8", "initial": "closed", "front_end": "sw",
                                "drive": "open_drain"}})
        self.assertEqual(closed.channels, [Channel.gpio_out(0, parse_pin("PD8"), 1, True)])


class RangeTests(ConfigCase):
    def test_dac(self):
        base = {"type": "dac_out", "pin": "PA4", "front_end": "amp"}
        for extra, severity, key, message in (
            ({"initial": 6.0}, "error", "initial", "outside the limits (0.4..5.6 V)"),
            ({"initial": 1, "limits_v": [0, 7]}, "error", "limits_v", "0..6 V"),
            ({"initial": 1, "limits_v": [-1, 5]}, "error", "limits_v", "0..6 V"),
            ({"initial": 1, "limits_v": [0, 5]}, "warning", "limits_v", "accurate only within 0.4..5.6 V"),
            ({"initial": 0, "unit": "%", "points": [[0, 0.5], [100, 5.8]]}, "error", "points", "100 % = 5.8 V"),
            ({"initial": 101, "unit": "%", "points": [[0, 0.5], [100, 4.5]]}, "error", "initial", "outside the points"),
        ):
            with self.subTest(extra=extra):
                self.assert_issue(severity, f"signals.X.{key}", message, {"X": {**base, **extra}})

    def test_adc_saturation(self):
        self.assert_issue("warning", "signals.X.points", "saturates at 3 V", {
            "X": {"type": "adc_in", "pin": "PA1", "unit": "bar", "points": [[0, 0.5], [10, 4.5]]}})

    def test_pwm(self):
        base = {"type": "pwm_out", "pin": "PE9"}
        for extra, key, message in (
            ({"initial": 0.5}, "initial", "outside the limits (1..100000 Hz, or 0"),
            ({"initial": 6000, "limits_hz": [1, 5000]}, "initial", "outside the limits (1..5000 Hz"),
            ({"initial": 10, "limits_hz": [0.5, 5000]}, "limits_hz", "generates 1..100000 Hz"),
            ({"initial": 10, "limits_hz": [1, 200000]}, "limits_hz", "generates 1..100000 Hz"),
            ({"initial": 0, "limits_hz": [1, 100], "unit": "km/h", "points": [[0, 0], [50, 500]]}, "points", "50 km/h"),
        ):
            with self.subTest(extra=extra):
                self.assert_issue("error", f"signals.X.{key}", message, {"X": {**base, **extra}})


class TimerRuleTests(ConfigCase):
    @staticmethod
    def pwm(pin: str, hertz: float) -> dict:
        return {"type": "pwm_out", "pin": pin, "initial": hertz}

    def test_different_frequencies_on_one_timer(self):
        self.assert_issue("error", "signals.B.initial", "2000 Hz, but A runs the same timer TIM1 at 1000 Hz",
                          {"A": self.pwm("PE9", 1000), "B": self.pwm("PE11", 2000)})
        # A stopped channel in between does not hide the conflict.
        self.assert_issue("error", "signals.C.initial", "TIM1", {
            "A": self.pwm("PE9", 0), "B": self.pwm("PE11", 1000), "C": self.pwm("PE13", 2000)})
        self.assert_issue("error", "signals.C.initial", "TIM1", {
            "A": self.pwm("PE9", 1000), "B": self.pwm("PE11", 0), "C": self.pwm("PE13", 2000)})

    def test_shared_frequency(self):
        signals = {"A": self.pwm("PE9", 0), "B": self.pwm("PE11", 2000), "C": self.pwm("PC6", 0)}
        self.assert_issue("warning", "signals.B.pin", "shares TIM1 with A", signals)
        # A stopped output takes the frequency its timer already has, otherwise the default.
        self.assertEqual(plan_of(signals).channels, [
            Channel.pwm_out(0, parse_pin("PE9"), 2000, 0), Channel.pwm_out(1, parse_pin("PE11"), 2000, 50),
            Channel.pwm_out(2, parse_pin("PC6"), 1000, 0)])

    def test_one_frequency_input_per_timer(self):
        self.assert_issue("error", "signals.B.pin", "PB10 needs TIM2, which A already uses",
                          {"A": {"type": "freq_in", "pin": "PB11"}, "B": {"type": "freq_in", "pin": "PB10"}})
        self.assertEqual(plan_of({"A": {"type": "freq_in", "pin": "PB11"},
                                  "B": {"type": "freq_in", "pin": "PA1", "pull": "up", "periods": 4, "timeout_ms": 50}
                                  }).channels[1], Channel.freq_in(1, parse_pin("PA1"), 1, 4, 50))


class ScalingTests(unittest.TestCase):
    def test_table(self):
        ntc = Curve(((-40, 4.5), (25, 2.5), (90, 0.9), (120, 0.5)))
        for value, volts in ((-40, 4.5), (25, 2.5), (57.5, 1.7), (90, 0.9), (105, 0.7), (120, 0.5)):
            self.assertAlmostEqual(ntc.physical(value), volts)
            self.assertAlmostEqual(ntc.value(volts), value)
        for value in (-41, 121):
            with self.assertRaisesRegex(ValueError, "outside the points"):
                ntc.physical(value)
        # Measurements beyond the table continue its end lines.
        self.assertAlmostEqual(ntc.value(0.3), 135)
        self.assertAlmostEqual(ntc.value(4.6), -43.25)

    def test_analog(self):
        scale = AnalogScale("%", Curve(((0, 0.5), (100, 4.5))), 2.0, 3.0, 4095, (0.4, 5.0))
        self.assertEqual([scale.counts(v) for v in (0, 50, 100)], [341, 1706, 3071])
        self.assertAlmostEqual(scale.value(4095 * 2.5 / 6), 50)
        for value in (0, 33, 100):  # one count is 0.037 %
            self.assertAlmostEqual(scale.value(scale.counts(value)), value, delta=0.02)
        self.assertEqual(scale.counts_from_volts(0.4), 273)
        for volts in (0.39, 5.01):
            with self.assertRaisesRegex(ValueError, "outside the limits"):
                scale.counts_from_volts(volts)

    def test_frequency(self):
        speed = FrequencyScale("km/h", Curve(((0, 0), (50, 500))), (1, 5000))
        self.assertEqual((speed.hertz(0), speed.hertz(25), speed.value(250)), (0, 250, 25))
        with self.assertRaisesRegex(ValueError, "0 for no signal"):
            speed.hertz(0.05)
        self.assertEqual(FrequencyScale("Hz", None).value(123.0), 123.0)


if __name__ == "__main__":
    unittest.main()
