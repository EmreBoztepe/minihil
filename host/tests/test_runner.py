from contextlib import redirect_stderr, redirect_stdout
from dataclasses import replace
from datetime import datetime
from hashlib import sha256
from io import StringIO
from pathlib import Path
from struct import pack, unpack
import unittest
from unittest.mock import patch
import xml.etree.ElementTree as ET

from minihil.__main__ import main
from minihil.device import Device
from minihil.protocol import ADC_IN, DAC_OUT, ENABLE_OUTPUTS, ERROR, FREQ_IN, GPIO_OUT, HEARTBEAT, PWM_OUT, READ
from minihil.protocol import RESET_TO_SAFE, RESPONSE, SET, SET_PWM
from minihil.report import RunInfo, html_report, junit_report, write_reports
from minihil.runner import Outcome, Runner
from test_apply import ProfileFirmware
from test_testcase import LOOPBACK_TESTS, ROOT, CaseFolder, case_data, shipped_cases


class LoopbackFirmware(ProfileFirmware):
    """Board with the loopback wires of profiles/loopback.yaml: every input is the channel after its output."""

    def __init__(self, dead_after: int | None = None, trips_after: int | None = None, **kwargs) -> None:
        super().__init__(**kwargs)
        self.dead_after = dead_after  # answers no more after this many READs
        self.trips_after = trips_after  # makes its outputs safe at this HEARTBEAT, like a watchdog or a reset
        self.pwm: dict[int, tuple[int, int]] = {}  # mHz, duty in 0.01 %
        self.reason = 1

    @property
    def dead(self) -> bool:
        return self.dead_after is not None and len(self.sent(READ)) >= self.dead_after

    def write(self, data: bytes) -> int:
        return len(data) if self.dead else super().write(data)

    def _answer(self, msg_type: int, payload: bytes) -> tuple[int, bytes]:
        if msg_type in self.reject:
            return ERROR, self.reject[msg_type]
        if msg_type == HEARTBEAT:
            if self.trips_after is not None and len(self.sent(HEARTBEAT)) >= self.trips_after:
                self.safe, self.reason = True, 2
            return RESPONSE, pack("<IBHH", 0, self.reason if self.safe else 0, 0, 0)
        if msg_type == RESET_TO_SAFE:
            self.safe, self.reason = True, 3
            return RESPONSE, b""
        if msg_type == ENABLE_OUTPUTS:
            for c in self.channels:
                if c.type == GPIO_OUT:
                    self.levels[c.index] = c.params[1]
                elif c.type == DAC_OUT:
                    self.levels[c.index] = unpack("<H", c.params[:2])[0]
                elif c.type == PWM_OUT:
                    self.pwm[c.index] = unpack("<IH", c.params[:6])
        elif msg_type in (SET, SET_PWM) and self.safe:
            return ERROR, b"\x08"
        elif msg_type == SET_PWM:
            index, mhz, duty = unpack("<BIH", payload)
            self.pwm[index] = mhz, duty
            return RESPONSE, b""
        elif msg_type == SET and payload[0] in self.pwm:
            self.pwm[payload[0]] = self.pwm[payload[0]][0], unpack("<H", payload[1:])[0]
            return RESPONSE, b""
        elif msg_type == READ:
            return RESPONSE, self._read(self.channels[payload[0]])
        return super()._answer(msg_type, payload)

    def _read(self, channel) -> bytes:
        source = channel.index - 1
        if channel.type == ADC_IN:
            counts = self.levels[source]
            return pack("<HHH", counts * 16, counts, counts)
        if channel.type == FREQ_IN:
            mhz, duty = self.pwm[source]
            ticks = round(84e9 / mhz)
            return pack("<IBIIIB", 84_000_000, 1, ticks, ticks * duty // 10000, 5, 1) if duty else (
                pack("<IBIIIB", 84_000_000, 0, 0, 0, 5, 0))
        return bytes([self.levels[source]])


class FakeTime:
    def __init__(self) -> None:
        self.now = 100.0

    def clock(self) -> float:
        return self.now

    def pause(self, seconds: float) -> None:
        self.now += seconds


class RunnerCase(CaseFolder):
    def run_steps(self, steps: list, port: LoopbackFirmware | None = None, **top):
        self.port = port or LoopbackFirmware()
        self.time = FakeTime()
        path = self.write(case_data(steps, **top))
        return Runner(Device(self.port), self.time.clock, self.time.pause).run(self.load(path)[0])

    def assert_made_safe(self) -> None:
        self.assertEqual(len(self.port.sent(RESET_TO_SAFE)), 1)
        self.assertEqual(self.port.sent(HEARTBEAT)[-1], b"\0\0")  # watchdog off
        self.assertTrue(self.port.safe)


class RunnerTests(RunnerCase):
    def test_repository_cases(self):
        time = FakeTime()
        port = LoopbackFirmware()
        runner = Runner(Device(port), time.clock, time.pause)
        results = {case.id: runner.run(case) for case in shipped_cases()}
        self.assertEqual({name: str(result.outcome) for name, result in results.items()},
                         {"dac_adc": "PASS", "gpio": "PASS", "intentional_fail": "FAIL", "pwm_freq": "PASS",
                          "loopback_smoke": "PASS"})
        self.assertEqual(results["intentional_fail"].problems, [
            "steps[3] DAC1_SENSE: expected 2 +/- 0.03 V, measured 1 V",
            "steps[4] PWM_SENSE: expected 1500 Hz +/- 1 %, measured 1000 Hz"])
        self.assertEqual((runner.info.board_id, port.safe), (1, True))

    def test_pass(self):
        result = self.run_steps([{"set": {"GPIO_OUT": "high"}}, {"expect": {"GPIO_SENSE": "high"}},
                                 {"measure": ["DAC1_SENSE", "PWM_SENSE.duty"]}],
                                setup=[{"set": {"DAC1_OUT": 1.5}}], teardown=[{"set": {"GPIO_OUT": "low"}}])
        self.assertEqual((result.outcome, result.problems), (Outcome.PASS, []))
        self.assertEqual([(s.phase, s.number, str(s.outcome)) for s in result.steps],
                         [("setup", 1, "DONE"), ("steps", 1, "DONE"), ("steps", 2, "PASS"), ("steps", 3, "DONE"),
                          ("teardown", 1, "DONE")])
        self.assertEqual([r.text for r in result.steps[3].readings], ["1.50037 V", "25 %"])
        self.assert_made_safe()

    def test_failure_does_not_stop_the_case(self):
        result = self.run_steps([{"expect": {"GPIO_SENSE": "high", "DAC1_SENSE": {"max": 1}}},
                                 {"expect": {"GPIO_SENSE": "low"}}], teardown=[{"set": {"DAC1_OUT": 1}}])
        self.assertEqual([str(s.outcome) for s in result.steps], ["FAIL", "PASS", "DONE"])
        self.assertEqual((result.outcome, result.problems),
                         (Outcome.FAIL, ["steps[1] GPIO_SENSE: expected high, measured low"]))
        self.assert_made_safe()

    def test_timeout(self):
        steps = [{"expect": {"GPIO_SENSE": "high"}, "timeout": "300 ms"}]
        result = self.run_steps(steps)
        self.assertEqual(result.outcome, Outcome.FAIL)
        self.assertAlmostEqual(result.steps[0].duration_s, 0.3, places=6)
        # The value arrives after 5 readings: the step ends there.
        port = LoopbackFirmware()
        read = port._read
        port._read = lambda channel: b"\1" if len(port.sent(READ)) >= 5 else read(channel)
        result = self.run_steps(steps, port)
        self.assertEqual((result.outcome, len(port.sent(READ))), (Outcome.PASS, 5))
        self.assertAlmostEqual(result.steps[0].duration_s, 0.04, places=6)

    def test_pwm_keeps_the_part_that_is_not_set(self):
        self.run_steps([{"set": {"PWM_OUT.duty": 40, "PWM_OUT": 5000}}, {"set": {"PWM_OUT": 100}},
                        {"set": {"PWM_OUT.duty": 10}}, {"set": {"PWM_OUT": 0}}, {"set": {"PWM_OUT.duty": 30}},
                        {"set": {"PWM_OUT": 200}}])
        self.assertEqual([unpack("<BIH", p) for p in self.port.sent(SET_PWM)],
                         [(6, 5_000_000, 4000), (6, 100_000, 4000), (6, 100_000, 1000), (6, 200_000, 3000)])
        self.assertEqual(self.port.sent(SET), [b"\6\0\0"] * 2)  # stopped, and still stopped

    def test_watchdog_is_fed_during_a_wait(self):
        self.run_steps([{"wait": "2 s"}])
        beats = self.port.sent(HEARTBEAT)
        self.assertEqual(beats, [pack("<H", 1000)] * 9 + [b"\0\0"])
        self.assertAlmostEqual(self.time.now, 102.0, places=6)

    def test_refused_command(self):
        result = self.run_steps([{"set": {"GPIO_OUT": "high"}}, {"expect": {"GPIO_SENSE": "low"}}],
                                LoopbackFirmware(reject={SET: b"\x07"}), teardown=[{"wait": "10 ms"}])
        self.assertEqual([str(s.outcome) for s in result.steps], ["ERROR", "NOT RUN", "DONE"])
        self.assertEqual(result.outcome, Outcome.ERROR)
        self.assertIn("steps[1] set GPIO_OUT = high: SET failed with device error 0x07 (INTERNAL)", result.problems[0])
        self.assert_made_safe()

    def test_board_leaves_the_test(self):
        result = self.run_steps([{"wait": "1 s"}, {"expect": {"GPIO_SENSE": "low"}}], LoopbackFirmware(trips_after=3))
        self.assertEqual([str(s.outcome) for s in result.steps], ["ERROR", "NOT RUN"])
        self.assertIn("safe state HEARTBEAT_TIMEOUT", result.problems[0])

    def test_silent_device(self):
        with patch("minihil.device._RESPONSE_TIMEOUT", 0.002):
            result = self.run_steps([{"measure": ["GPIO_SENSE"]}, {"expect": {"GPIO_SENSE": "low"}}],
                                    LoopbackFirmware(dead_after=1), teardown=[{"set": {"GPIO_OUT": "low"}}])
        self.assertEqual([str(s.outcome) for s in result.steps], ["DONE", "ERROR", "ERROR"])
        self.assertIn("READ timed out after 4 attempts", result.steps[1].message)
        self.assertIn("The safe state is not confirmed: RESET_TO_SAFE timed out", result.errors[0])

    def test_wrong_board(self):
        result = self.run_steps([{"expect": {"GPIO_SENSE": "low"}}], LoopbackFirmware(board_id=2),
                                teardown=[{"set": {"GPIO_OUT": "low"}}])
        self.assertEqual([str(s.outcome) for s in result.steps], ["NOT RUN", "NOT RUN"])
        self.assertEqual(result.outcome, Outcome.ERROR)
        self.assertIn("could not start: The profile is for stm32f407_disco", result.problems[0])
        self.assertEqual(self.port.sent(ENABLE_OUTPUTS), [])

    def test_interrupt_makes_the_board_safe(self):
        self.port, case = LoopbackFirmware(), self.load(self.write(case_data([{"wait": "1 s"}])))[0]
        with self.assertRaises(KeyboardInterrupt), patch("minihil.runner.sleep") as pause:
            pause.side_effect = KeyboardInterrupt
            Runner(Device(self.port), pause=pause).run(case)
        self.assert_made_safe()


class ProgressTests(RunnerCase):
    """What the desktop application uses: progress while a test runs, and stopping it."""

    def run_until(self, stop_at_s: float, steps: list, **top):
        self.port, self.time, self.seen, self.beats = LoopbackFirmware(), FakeTime(), [], []
        runner = Runner(Device(self.port), self.time.clock, self.time.pause, self.seen.append, self.beats.append,
                        lambda: self.time.now >= 100.0 + stop_at_s)
        return runner.run(self.load(self.write(case_data(steps, **top)))[0])

    def test_steps_and_heartbeats_are_reported(self):
        result = self.run_until(99, [{"wait": "600 ms"}, {"expect": {"GPIO_SENSE": "low"}}])
        self.assertEqual((result.outcome, result.stopped), (Outcome.PASS, False))
        self.assertEqual(self.seen, result.steps)
        self.assertEqual([status.is_safe for status in self.beats], [False, False])

    def test_stop_during_a_wait(self):
        result = self.run_until(0.5, [{"set": {"GPIO_OUT": "high"}}, {"wait": "60 s"}, {"set": {"DAC1_OUT": 1}}],
                                teardown=[{"set": {"GPIO_OUT": "low"}}])
        self.assertEqual([str(s.outcome) for s in result.steps], ["DONE", "NOT RUN", "NOT RUN", "NOT RUN"])
        self.assertEqual((result.outcome, result.stopped), (Outcome.ERROR, True))
        self.assertEqual(result.problems, ["Stopped by the user before the end"])
        self.assertLess(result.duration_s, 0.6)
        self.assertEqual(len(self.port.sent(SET)), 1)  # neither the next step nor the teardown
        self.assert_made_safe()

    def test_stop_during_an_expect(self):
        result = self.run_until(0.5, [{"expect": {"GPIO_SENSE": "high"}, "timeout": "60 s"}])
        self.assertEqual((result.outcome, result.stopped), (Outcome.ERROR, True))
        self.assertLess(result.duration_s, 0.6)
        self.assert_made_safe()

    def test_stop_before_the_start_never_enables_the_outputs(self):
        result = self.run_until(0, [{"expect": {"GPIO_SENSE": "low"}}])
        self.assertEqual((result.outcome, result.stopped), (Outcome.ERROR, True))
        self.assertEqual(self.port.sent(ENABLE_OUTPUTS), [])
        self.assert_made_safe()


class ReportTests(RunnerCase):
    def results(self):
        good = self.run_steps([{"expect": {"GPIO_SENSE": "low"}}], case_id="good")
        bad = self.run_steps([{"name": "<b>&", "expect": {"GPIO_SENSE": "high"}}], case_id="bad")
        broken = self.run_steps([{"set": {"GPIO_OUT": "low"}}], LoopbackFirmware(reject={SET: b"\x07"}), case_id="broken")
        info = Runner(Device(LoopbackFirmware()))._device.get_info()
        return RunInfo(self.folder, "COM7", datetime(2026, 1, 2, 3, 4, 5).astimezone(), info, 3), [good, bad, broken]

    def test_junit(self):
        root = ET.fromstring(junit_report(*self.results()))
        suite = root.find("testsuite")
        self.assertEqual([suite.get(k) for k in ("tests", "failures", "errors")], ["3", "1", "1"])
        cases = {case.get("name"): case for case in suite.findall("testcase")}
        self.assertIsNone(cases["good"].find("failure"))
        self.assertIn("expected high, measured low", cases["bad"].find("failure").get("message"))
        self.assertIn("device error 0x07", cases["broken"].find("error").text)
        properties = {p.get("name"): p.get("value") for p in suite.iter("property")}
        self.assertEqual([properties[k] for k in ("Firmware", "Protocol", "Port", "Link retries")],
                         ["0.1.0", "v1", "COM7", "3"])
        for role, path in (("profile", ROOT / "profiles/loopback.yaml"),
                           ("hardware", ROOT / "hardware/stm32f407_disco.yaml")):
            self.assertEqual(properties[f"SHA-256 {role} {path.name}"], sha256(path.read_bytes()).hexdigest())

    def test_html(self):
        page = html_report(*self.results())
        self.assertIn("&lt;b&gt;&amp;", page)
        self.assertNotIn("<b>&<", page)
        self.assertIn("1 <span class=\"verdict PASS\">PASS</span>, 1 <span class=\"verdict FAIL\">", page)
        self.assertEqual((page.count("<details>"), page.count("<details open>")), (1, 2))  # problems are unfolded

    def test_notice(self):
        run, results = self.results()
        self.assertNotIn("Notice", html_report(run, results))
        run = replace(run, notice="Simulated <board>")
        self.assertIn("Simulated &lt;board&gt;", html_report(run, results).split("<table")[0])
        properties = ET.fromstring(junit_report(run, results)).iter("property")
        self.assertIn(("Notice", "Simulated <board>"), [(p.get("name"), p.get("value")) for p in properties])

    def test_control_characters_and_no_device(self):
        run, results = self.results()
        results[2].errors.append("bad \x00\x1b byte")
        root = ET.fromstring(junit_report(RunInfo(run.path, run.port, run.started, None), results))
        self.assertIn("bad ?? byte", root.find(".//error").text)
        self.assertIn("no answer", [p.get("value") for p in root.iter("property")])

    def test_folders_are_never_reused(self):
        run, results = self.results()
        first, second = (write_reports(self.folder / "out", run, results) for _ in range(2))
        self.assertEqual(first.name, f"2026-01-02_030405_{self.folder.name}")
        self.assertEqual(second.name, first.name + "_2")
        self.assertEqual(sorted(p.name for p in second.iterdir()), ["junit.xml", "report.html"])

    def test_file_in_place_of_the_report_folder(self):
        run, results = self.results()
        with self.assertRaises(FileExistsError):
            write_reports(self.write("", "reports"), run, results)


class RunCommandTests(CaseFolder):
    def run_cli(self, path: Path, port: LoopbackFirmware | None = None) -> tuple[int, str, str, bool]:
        output, errors = StringIO(), StringIO()
        with patch("minihil.__main__.serial.Serial") as serial, redirect_stdout(output), redirect_stderr(errors):
            serial.return_value.__enter__.return_value = port or LoopbackFirmware()
            status = main(["run", str(path), "COM7", "--profiles-dir", str(ROOT / "profiles"),
                           "--report-dir", str(self.folder / "out")])
        return status, output.getvalue(), errors.getvalue(), serial.called

    def test_exit_status(self):
        good = self.write(case_data([{"expect": {"GPIO_SENSE": "low"}}]))
        status, output, errors, _ = self.run_cli(good)
        self.assertEqual(status, 0)
        self.assertIn("PASS   t  (", output)
        self.assertIn("1 tests: 1 PASS, 0 FAIL, 0 ERROR", output)
        self.assertEqual(errors.count("PA4 is shared"), 1)
        status, output, _, _ = self.run_cli(LOOPBACK_TESTS / "intentional_fail.yaml")
        self.assertEqual(status, 1)
        self.assertIn("steps[3] DAC1_SENSE: expected 2 +/- 0.03 V, measured 1", output)
        status, output, _, _ = self.run_cli(good, LoopbackFirmware(board_id=2))
        self.assertEqual(status, 2)
        self.assertEqual(len(list((self.folder / "out").glob("*/junit.xml"))), 3)

    def test_invalid_file_never_opens_the_port(self):
        self.write(case_data([{"set": {"NOPE": 1}}]))
        status, _, errors, opened = self.run_cli(self.folder)
        self.assertEqual((status, opened), (2, False))
        self.assertIn("error: t.yaml: steps[1].set.NOPE: the profile has no signal NOPE", errors)
        self.assertFalse((self.folder / "out").exists())


if __name__ == "__main__":
    unittest.main()
