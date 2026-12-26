from copy import deepcopy
from pathlib import Path
from random import Random
import unittest

from minihil.config.plan import load_plan
from minihil.config.profiletext import FRONT_ENDS, SIGNALS, ProfileText

PROFILES = sorted((Path(__file__).resolve().parents[2] / "profiles").glob("*.yaml"))
TEXT = """# about the file
format: 0
profile:
  id: p   # the id
  name: Old name
  hardware: stm32f407_disco

front_ends:
  amp: {gain: 2.0}      # op-amp
  sw:  {switch: gnd}

# about the signals
signals:
  # ---- Sensors ----
  A:
    type: dac_out
    pin: PA4            # the only free DAC
    front_end: amp
    initial: 1.0

  # ---- Switches ----
  B: {type: gpio_out, pin: PD8, front_end: sw, initial: open}   # TBC
  # belongs to C
  C: {type: gpio_out, pin: PD9, front_end: sw, initial: open}

# about the rest
unmapped:
  - {pins: [X], reason: "not used"}
"""


class ProfileTextTests(unittest.TestCase):
    def setUp(self):
        self.profile = ProfileText(TEXT)

    def assert_text(self, result: ProfileText, *replacements: tuple[str, str]) -> None:
        expected = TEXT
        for old, new in replacements:
            self.assertEqual(expected.count(old), 1, old)
            expected = expected.replace(old, new)
        self.assertEqual(result.text, expected)

    def test_a_changed_value_changes_nothing_else(self):
        self.assert_text(self.profile.replace(SIGNALS, "A", {**self.profile.signals["A"], "pin": "PA5"}), ("PA4 ", "PA5 "))
        self.assert_text(self.profile.replace(SIGNALS, "B", {**self.profile.signals["B"], "pin": "PD10"}), ("PD8", "PD10"))
        self.assert_text(self.profile.replace(FRONT_ENDS, "amp", {"gain": 3}), ("2.0", "3"))
        self.assert_text(self.profile.with_info("name", "New: name"), ("Old name", "'New: name'"))
        self.assertIs(self.profile.replace(SIGNALS, "A", dict(self.profile.signals["A"])), self.profile)

    def test_fields_come_and_go(self):
        fields = {key: value for key, value in self.profile.signals["A"].items() if key != "front_end"}
        self.assert_text(self.profile.replace(SIGNALS, "A", {**fields, "limits_v": [0.4, 2]}),
                         ("    front_end: amp\n    initial: 1.0\n", "    initial: 1.0\n    limits_v: [0.4, 2]\n"))
        self.assert_text(self.profile.replace(SIGNALS, "B", {**self.profile.signals["B"], "drive": "open_drain"}),
                         ("PD8, front_end: sw, initial: open}", "PD8, front_end: sw, initial: open, drive: open_drain}"))

    def test_rename(self):
        self.assert_text(self.profile.rename(SIGNALS, "B", "NO"), ("  B: ", "  'NO': "))
        self.assertEqual(list(self.profile.rename(SIGNALS, "B", "Z").signals), ["A", "Z", "C"])
        changed = self.profile.rename(FRONT_ENDS, "sw", "relay")
        self.assertEqual([changed.signals[name]["front_end"] for name in "ABC"], ["amp", "relay", "relay"])
        self.assertIn("  relay:  {switch: gnd}", changed.text)
        with self.assertRaisesRegex(ValueError, "already used"):
            self.profile.rename(SIGNALS, "B", "C")

    def test_headlines_stay_and_own_comments_go_along(self):
        self.assert_text(self.profile.remove(SIGNALS, "C"),
                         ("  # belongs to C\n  C: {type: gpio_out, pin: PD9, front_end: sw, initial: open}\n", ""))
        without = self.profile.remove(SIGNALS, "B").text
        self.assertIn("  # ---- Switches ----\n  # belongs to C\n  C: {", without)
        moved = self.profile.move(SIGNALS, "C", "B")
        self.assertEqual(list(moved.signals), ["A", "C", "B"])
        self.assertIn("  # ---- Switches ----\n  # belongs to C\n  C: {", moved.text)
        self.assertEqual(list(moved.move(SIGNALS, "C", "B").signals), ["A", "B", "C"])
        self.assertIn("  # ---- Sensors ----\n  B: {", self.profile.move(SIGNALS, "B", "A").text)

    def test_insert(self):
        new = {"type": "gpio_in", "pin": "PD11"}
        self.assert_text(self.profile.insert(SIGNALS, "N", new, after="A"),
                         ("    initial: 1.0\n", "    initial: 1.0\n  N: {type: gpio_in, pin: PD11}\n"))
        self.assert_text(self.profile.insert(SIGNALS, "N", new),
                         ("initial: open}\n\n# about the rest", "initial: open}\n  N: {type: gpio_in, pin: PD11}\n\n# about the rest"))
        with self.assertRaises(ValueError):
            self.profile.insert(SIGNALS, "A", new)

    def test_empty_and_missing_sections(self):
        empty = ProfileText("format: 0\n\nprofile:\n  id: p\n\n# signals\nsignals: {}\n")
        filled = empty.insert(SIGNALS, "A", {"pin": "PA1"}).insert(FRONT_ENDS, "amp", {"gain": 2})
        self.assertEqual(filled.text, "format: 0\n\nprofile:\n  id: p\n\nfront_ends:\n  amp: {gain: 2}\n\n"
                                      "# signals\nsignals:\n  A: {pin: PA1}\n")
        self.assertEqual(filled.remove(SIGNALS, "A").signals, {})
        self.assertEqual(ProfileText("format: 0\n").insert(SIGNALS, "A", {}).text, "format: 0\nsignals:\n  A: {}\n")

    def test_unusable_files(self):
        for text in ("", "- 1\n", "signals: [1]\n", "a: [\n", "signals:\n  A: {pin: PA1}\n  A: {pin: PA2}\n"):
            with self.subTest(text), self.assertRaises(ValueError):
                ProfileText(text)
        self.assertEqual(ProfileText("signals: {A: 5}\n").replace(SIGNALS, "A", {"pin": "PA1"}).signals, {"A": {"pin": "PA1"}})

    def test_random_edits_never_change_anything_else(self):
        random = Random(1)
        for path in PROFILES:
            text = path.read_text(encoding="utf-8")
            for _ in range(12):
                profile = ProfileText(text)
                for _ in range(8):
                    section = random.choice((SIGNALS, SIGNALS, FRONT_ENDS))
                    names = list(profile.sections[section])
                    name = random.choice(names) if names else None
                    expected = deepcopy(profile.sections)
                    match random.choice(("insert", "remove", "move", "rename", "replace")) if names else "insert":
                        case "insert":
                            profile = profile.insert(section, f"N{random.random()}", {"pin": "PA1"}, after=name)
                        case "remove":
                            profile = profile.remove(section, name)
                            del expected[section][name]
                            self.assertEqual(profile.sections, expected)
                        case "move":
                            profile = profile.move(section, name, random.choice(names))
                        case "rename":
                            profile = profile.rename(section, name, f"R{random.random()}")
                        case "replace":
                            fields = {**profile.sections[section][name], "pin": "PB1", "new": [1, 2]}
                            fields.pop(random.choice(list(fields)))
                            profile = profile.replace(section, name, fields)
                    self.assertEqual(ProfileText(profile.text).sections, profile.sections)

    def test_comments_of_the_shipped_profiles_survive_values(self):
        for path in PROFILES:
            text = path.read_text(encoding="utf-8")
            profile = ProfileText(text)
            for name, fields in profile.signals.items():
                changed = profile.replace(SIGNALS, name, {**fields, "pin": "PH9"})
                self.assertEqual([line.partition("#")[2] for line in changed.text.split("\n")],
                                 [line.partition("#")[2] for line in text.split("\n")])

    def test_text_instead_of_the_file(self):
        path = next(path for path in PROFILES if path.stem == "loopback")
        text = path.read_text(encoding="utf-8").replace("pin: PE7", "pin: PE2")
        self.assertEqual(load_plan(path, text=text).profile.signals["GPIO_OUT"].pin, "PE2")
