from pathlib import Path
from tempfile import TemporaryDirectory
import unittest

import yaml

from minihil.config import Case, ConfigError, check_case, load_cases

ROOT = Path(__file__).resolve().parents[2]
LOOPBACK_TESTS = ROOT / "testcases" / "loopback"
# By name, because users add tests of their own to this folder.
SHIPPED_TESTS = [LOOPBACK_TESTS / f"{name}.yaml" for name in ("dac_adc", "gpio", "intentional_fail", "pwm_freq", "smoke")]


def shipped_cases() -> list[Case]:
    return [load_cases(path)[0] for path in SHIPPED_TESTS]  # finds profiles/ and hardware/ on its own


def case_data(steps: list, case_id: str = "t", profile: str = "loopback", **top) -> dict:
    return {"format": 0, "test": {"id": case_id, "name": "T", "profile": profile}, "steps": steps, **top}


class CaseFolder(unittest.TestCase):
    def setUp(self):
        folder = TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        self.folder = Path(folder.name)

    def write(self, data, name: str = "t.yaml") -> Path:
        path = self.folder / name
        path.write_text(data if isinstance(data, str) else yaml.safe_dump(data, sort_keys=False), encoding="utf-8")
        return path

    def load(self, path: Path | None = None):
        return load_cases(path or self.folder, ROOT / "profiles")

    def issues(self, data=None) -> list[str]:
        if data is not None:
            self.write(data)
        with self.assertRaises(ConfigError) as caught:
            self.load()
        return [str(issue) for issue in caught.exception.issues]


class LoadTests(CaseFolder):
    def test_repository_files(self):
        cases = shipped_cases()
        self.assertEqual([case.id for case in cases],
                         ["dac_adc", "gpio", "intentional_fail", "pwm_freq", "loopback_smoke"])
        self.assertEqual([file.role for file in cases[0].files], ["test case", "profile", "hardware"])
        self.assertEqual([note for case in cases for note in case.notes], [])

    def test_cases_of_a_folder_share_their_plan(self):
        for path in SHIPPED_TESTS:
            self.write(path.read_text(encoding="utf-8"), path.name)
        cases = self.load()
        self.assertEqual(len(cases), len(SHIPPED_TESTS))
        self.assertTrue(all(case.plan is cases[0].plan for case in cases))

    def test_edited_text_is_checked_without_saving(self):
        path = LOOPBACK_TESTS / "not_written.yaml"
        text = yaml.safe_dump(case_data([{"expect": {"GPIO_SENSE": "low"}}]))
        self.assertEqual(check_case(path, text).id, "t")
        with self.assertRaises(ConfigError) as caught:
            check_case(path, text.replace("GPIO_SENSE", "NOWHERE"))
        self.assertIn("NOWHERE", str(caught.exception))
        self.assertFalse(path.exists())

    def test_values_are_resolved(self):
        self.write(case_data([
            {"set": {"DAC2_OUT": 50, "GPIO_OUT": "high", "PWM_OUT": 5000, "PWM_OUT.duty": 40}},
            {"expect": {"DAC1_SENSE": {"value": 1.5, "tolerance": 0.03}, "DAC2_SENSE": {"min": 1, "max": 2},
                        "PWM_SENSE": {"value": -200, "tolerance_pct": 10}, "PWM_SENSE.duty": {"max": 60},
                        "GPIO_SENSE": "low"}, "timeout": "1.5 s"},
            {"expect": {"PWM_SENSE": "no_signal", "DAC1_SENSE": {"min": 1}}}, {"wait": "20ms"}]))
        write, expect, last, wait = self.load()[0].steps
        self.assertEqual([w.raw for w in write.writes], [2048, 1, 5000, 40])
        self.assertEqual([(c.word, round(c.low, 6), round(c.high, 6)) for c in expect.criteria[:4]],
                         [(None, 1.47, 1.53), (None, 1, 2), (None, -220, -180), (None, float("-inf"), 60)])
        self.assertEqual([c.expected for c in expect.criteria + last.criteria],
                         ["1.5 +/- 0.03 V", "1 .. 2 %", "-200 Hz +/- 10 %", "at most 60 %", "low",
                          "no_signal", "at least 1 V"])
        self.assertEqual((expect.seconds, wait.seconds, wait.text), (1.5, 0.02, "wait 20 ms"))

    def test_criteria(self):
        self.write(case_data([{"expect": {"DAC1_SENSE": {"value": 1.5, "tolerance": 0.1}, "GPIO_SENSE": "high",
                                          "PWM_SENSE": {"min": 10}}}]))
        volts, level, hertz = self.load()[0].steps[0].criteria
        self.assertEqual([volts.met(v) for v in (1.39, 1.4, 1.6, 1.61)], [False, True, True, False])
        self.assertEqual([level.met(v) for v in ("high", "low")], [True, False])
        self.assertEqual([hertz.met(v) for v in ("no_signal", 9.9, 10)], [False, False, True])

    def test_behind_a_switch(self):
        self.write(case_data([{"set": {"DIGITAL_INPUT_3": "closed"}},
                              {"expect": {"DIGITAL_OUTPUT_1": {"min": 10}}}], profile="vehicle_ecu"))
        self.assertEqual(self.load()[0].steps[0].writes[0].raw, 1)

    def test_step_problems(self):
        number = {"value": 1, "tolerance": 1}
        for step, where, message in (
            ({}, "steps[1]", "expected exactly one of set, wait, expect, measure"),
            ({"set": {"GPIO_OUT": "low"}, "wait": "1 s"}, "steps[1]", "got set, wait"),
            ({"wait": "1 s", "timeout": "1 s"}, "steps[1]", "timeout belongs to expect"),
            ({"wait": 10}, "steps[1].wait", "duration such as 50 ms or 2 s, got 10"),
            ({"wait": "0 ms"}, "steps[1].wait", "duration"),
            ({"wait": "5 min"}, "steps[1].wait", "duration"),
            ({"delay": "1 s"}, "steps[1].delay", "unknown key"),
            ({"set": {}}, "steps[1].set", "at least 1"),
            ({"set": {"NOPE": 1}}, "steps[1].set.NOPE", "the profile has no signal NOPE"),
            ({"set": {"PA4": 1}}, "steps[1].set.PA4", "no signal PA4"),
            ({"set": {"DAC1_SENSE": 1}}, "steps[1].set.DAC1_SENSE", "an input cannot be set"),
            ({"set": {"DAC1_OUT": 2.9}}, "steps[1].set.DAC1_OUT", "outside the limits (0.2..2.8 V)"),
            ({"set": {"DAC2_OUT": 101}}, "steps[1].set.DAC2_OUT", "outside the points"),
            ({"set": {"DAC1_OUT": "high"}}, "steps[1].set.DAC1_OUT", "expected a number, got 'high'"),
            ({"set": {"DAC1_OUT": True}}, "steps[1].set.DAC1_OUT", "expected a number, got True"),
            ({"set": {"GPIO_OUT": 1}}, "steps[1].set.GPIO_OUT", "expected low or high, got 1"),
            ({"set": {"GPIO_OUT": "closed"}}, "steps[1].set.GPIO_OUT", "expected low or high"),
            ({"set": {"PWM_OUT": 200000}}, "steps[1].set.PWM_OUT", "outside the limits"),
            ({"set": {"PWM_OUT.duty": 101}}, "steps[1].set.PWM_OUT.duty", "duty must be 0..100"),
            ({"set": {"PWM_OUT.phase": 1}}, "steps[1].set.PWM_OUT.phase", "no 'phase', only duty"),
            ({"set": {"DAC1_OUT.duty": 1}}, "steps[1].set.DAC1_OUT.duty", "dac_out has no 'duty'"),
            ({"expect": {"DAC1_OUT": number}}, "steps[1].expect.DAC1_OUT", "only inputs can be measured"),
            ({"measure": ["GPIO_OUT"]}, "steps[1].measure.GPIO_OUT", "only inputs can be measured"),
            ({"expect": {"DAC1_SENSE": 1.5}}, "steps[1].expect.DAC1_SENSE", "{value: ..., tolerance: ...}"),
            ({"expect": {"DAC1_SENSE": "no_signal"}}, "steps[1].expect.DAC1_SENSE", "got 'no_signal'"),
            ({"expect": {"PWM_SENSE.duty": "no_signal"}}, "steps[1].expect.PWM_SENSE.duty", "got 'no_signal'"),
            ({"expect": {"GPIO_SENSE": number}}, "steps[1].expect.GPIO_SENSE", "expected low or high"),
            ({"expect": {"DAC1_SENSE": {"value": 1}}}, "steps[1].expect.DAC1_SENSE", "either tolerance or"),
            ({"expect": {"DAC1_SENSE": {**number, "tolerance_pct": 1}}}, "steps[1].expect.DAC1_SENSE", "either"),
            ({"expect": {"DAC1_SENSE": {**number, "max": 1}}}, "steps[1].expect.DAC1_SENSE", "either value or"),
            ({"expect": {"DAC1_SENSE": {"value": 0, "tolerance_pct": 1}}}, "steps[1].expect.DAC1_SENSE", "use tol"),
            ({"expect": {"DAC1_SENSE": {"min": 2, "max": 1}}}, "steps[1].expect.DAC1_SENSE", "min is greater"),
            ({"expect": {"DAC1_SENSE": {}}}, "steps[1].expect.DAC1_SENSE", "expected value with a tolerance"),
            ({"expect": {"DAC1_SENSE": {"value": 1, "tolerance": 0}}}, "steps[1].expect.DAC1_SENSE.tolerance", "0"),
            ({"expect": {"DAC1_SENSE": {"value": 1, "tol": 1}}}, "steps[1].expect.DAC1_SENSE.tol", "unknown key"),
        ):
            with self.subTest(step=step):
                found = self.issues(case_data([step]))
                self.assertTrue(any(i.startswith(f"error: t.yaml: {where}: ") and message in i for i in found), found)

    def test_shared_timer_keeps_its_frequency(self):
        profile = {"format": 0, "profile": {"id": "p", "name": "P", "hardware": "stm32f407_disco"}, "signals": {
            "A": {"type": "pwm_out", "pin": "PE9", "initial": 1000}, "B": {"type": "pwm_out", "pin": "PE11", "initial": 0}}}
        (self.folder / "profiles").mkdir()
        (self.folder / "profiles" / "p.yaml").write_text(yaml.safe_dump(profile), encoding="utf-8")
        path = self.write(case_data([{"set": {"A": 0, "B": 1000}}, {"set": {"B": 2000}}], profile="p"))
        with self.assertRaisesRegex(ConfigError, r"^error: t.yaml: steps\[2\].set.B: 2000 Hz.*stays at 1000 Hz$"):
            load_cases(path, hardware_dir=ROOT / "hardware")

    def test_all_problems_are_reported_together(self):
        self.write(case_data([{"set": {"X": 1, "GPIO_OUT": 5}}], teardown=[{"set": {"Y": 1}}]), "a.yaml")
        self.write(case_data([{"wait": 1}], case_id="b"), "b.yaml")
        self.assertEqual([i.split(": ")[1:3] for i in self.issues()],
                         [["a.yaml", "steps[1].set.X"], ["a.yaml", "steps[1].set.GPIO_OUT"],
                          ["a.yaml", "teardown[1].set.Y"], ["b.yaml", "steps[1].wait"]])

    def test_file_problems(self):
        good = case_data([{"expect": {"GPIO_SENSE": "low"}}])
        for data, message in (
            ({**good, "steps": []}, "t.yaml: steps: "), ({**good, "format": 1}, "t.yaml: format: "),
            ({**good, "extra": 1}, "t.yaml: extra: unknown key"),
            ({**good, "test": {**good["test"], "id": "a b"}}, "t.yaml: test.id: "),
            ({**good, "test": {**good["test"], "profile": "nope"}}, "t.yaml: test.profile: no nope.yaml in "),
            ("steps: [", "t.yaml"),
        ):
            with self.subTest(message=message):
                self.assertIn(message, self.issues(data)[0])

    def test_folder_problems(self):
        self.assertIn("no *.yaml test files", self.issues()[0])
        good = case_data([{"expect": {"GPIO_SENSE": "low"}}])
        self.write(good, "a.yaml")
        self.write(good, "b.yaml")
        self.assertEqual(self.issues(), ["error: b.yaml: test.id: t is already used by a.yaml"])

    def test_broken_profile_is_reported_once(self):
        (self.folder / "p").mkdir()
        (self.folder / "p" / "loopback.yaml").write_text("format: 0\n", encoding="utf-8")
        for name in ("a", "b"):
            self.write(case_data([{"wait": "1 s"}], case_id=name), f"{name}.yaml")
        with self.assertRaises(ConfigError) as caught:
            load_cases(self.folder, self.folder / "p")
        self.assertEqual([issue.where for issue in caught.exception.issues],
                         ["loopback.yaml: profile", "loopback.yaml: signals", "b.yaml: test.profile"])

    def test_case_without_expect_is_noted(self):
        self.write(case_data([{"measure": ["DAC1_SENSE"]}]))
        self.assertIn("cannot fail", str(self.load()[0].notes[0]))


if __name__ == "__main__":
    unittest.main()
