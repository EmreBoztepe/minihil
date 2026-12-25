from copy import deepcopy
from random import Random
import unittest

import yaml

from minihil.config.casetext import CaseText
from minihil.config.testcase import PHASES
from test_testcase import SHIPPED_TESTS

TEXT = """# about the file
format: 0
test:
  id: t   # the id
  name: Old name
  profile: loopback

# about the steps
steps:
  - set: {A: 1.0}      # volts

  # why we wait
  - wait: 10 ms
  - name: Check
    expect:
      B: {value: 1.0, tolerance: 0.1}   # tight
      C: low
    timeout: 1 s       # long

# about the end
teardown:
  - set: {A: 0}
# last line
"""


class CaseTextTests(unittest.TestCase):
    def setUp(self):
        self.case = CaseText(TEXT)

    def assert_text(self, result: CaseText, *replacements: tuple[str, str]) -> None:
        expected = TEXT
        for old, new in replacements:
            self.assertEqual(expected.count(old), 1, old)
            expected = expected.replace(old, new)
        self.assertEqual(result.text, expected)

    def test_content(self):
        self.assertEqual(self.case.info, {"id": "t", "name": "Old name", "profile": "loopback"})
        self.assertEqual([len(self.case.phases[phase]) for phase in PHASES], [0, 3, 1])

    def test_a_changed_value_changes_nothing_else(self):
        step = deepcopy(self.case.phases["steps"][2])
        step["expect"]["B"] = {"value": 2.5, "tolerance": 0.1}
        step["timeout"] = "500 ms"
        self.assert_text(self.case.replace("steps", 2, step), ("value: 1.0", "value: 2.5"), ("1 s ", "500 ms "))
        self.assert_text(self.case.replace("steps", 0, {"set": {"D": "high"}}), ("{A: 1.0}", "{D: high}"))

    def test_name_of_a_step(self):
        steps = self.case.phases["steps"]
        for index in range(len(steps)):
            named = self.case.with_name("steps", index, "yes")  # a word that YAML reads as true
            self.assertEqual(named.phases["steps"][index]["name"], "yes")
            old = [line.strip(" -") for line in TEXT.split("\n") if "name:" not in line]
            new = [line.strip(" -") for line in named.text.split("\n") if "name:" not in line]
            self.assertEqual(new, old)  # comments too
            if "name" not in steps[index]:
                self.assertEqual(named.with_name("steps", index, "").text, TEXT)
            self.assertNotIn("name", named.with_name("steps", index, "").phases["steps"][index])
        flow = CaseText("test: {name: a}\nsteps: [{wait: 1 s}]\n").with_name("steps", 0, "x")
        self.assertEqual(flow.phases["steps"], [{"name": "x", "wait": "1 s"}])

    def test_another_kind_of_value(self):
        step = deepcopy(self.case.phases["steps"][2])
        step["expect"]["B"] = {"min": 1, "max": 2}
        self.assert_text(self.case.replace("steps", 2, step), ("{value: 1.0, tolerance: 0.1}", "{min: 1, max: 2}"))

    def test_a_new_key_writes_the_step_again_below_its_comment(self):
        self.assert_text(self.case.replace("steps", 1, {"name": "a: b # c", "wait": "2 s"}),
                         ("  - wait: 10 ms\n", "  - name: 'a: b # c'\n    wait: 2 s\n"))

    def test_insert(self):
        self.assert_text(self.case.insert("steps", 1, {"wait": "5 ms"}),
                         ("# volts\n", "# volts\n  - wait: 5 ms\n"))
        self.assert_text(self.case.insert("steps", 3, {"measure": ["B"]}),
                         ("# long\n", "# long\n  - measure: [B]\n"))

    def test_remove_takes_the_comment_along(self):
        self.assert_text(self.case.remove("steps", 1), ("\n  # why we wait\n  - wait: 10 ms\n", ""))

    def test_move_takes_the_comment_along(self):
        self.assert_text(self.case.move("steps", 1, "steps", 0),
                         ("  - set: {A: 1.0}      # volts\n\n  # why we wait\n  - wait: 10 ms\n",
                          "  # why we wait\n  - wait: 10 ms\n  - set: {A: 1.0}      # volts\n"))

    def test_phases_come_and_go(self):
        self.assert_text(self.case.move("steps", 0, "setup", 0),
                         ("# about the steps\n", "setup:\n  - set: {A: 1.0}      # volts\n\n# about the steps\n"),
                         ("steps:\n  - set: {A: 1.0}      # volts\n\n", "steps:\n"))
        without = self.case.remove("teardown", 0)
        self.assertNotIn("teardown", without.text)
        self.assertEqual(without.insert("teardown", 0, {"wait": "1 s"}).phases["teardown"], [{"wait": "1 s"}])

    def test_last_step_can_be_removed_and_added_again(self):
        case = CaseText("steps:\n  - wait: 1 s\n")
        empty = case.remove("steps", 0)
        self.assertEqual(empty.text, "steps: []\n")
        self.assertEqual(empty.insert("steps", 0, {"wait": "2 s"}).text, "steps:\n  - wait: 2 s\n")

    def test_info(self):
        self.assert_text(self.case.with_info("name", "Yeni: ad"), ("Old name", "'Yeni: ad'"))
        flow = CaseText("test: {id: a, name: b}\nsteps: [{wait: 1 s}]\n").with_info("name", "x, y")
        self.assertEqual(flow.info, {"id": "a", "name": "x, y"})

    def test_text_that_is_no_test(self):
        for text in ("", "a: [", "- 1", "{steps: []}", "steps: {a: 1}", "a: 1\n\tb"):
            with self.subTest(text=text), self.assertRaises(ValueError):
                CaseText(text)

    def test_unusual_layouts(self):
        for text in ("steps:\n- wait: 1 s\n- set: {A: 1}\nteardown:\n    - wait: 2 s\n",  # two indentations
                     "steps: [{wait: 1 s}, {set: {A: 1}}]  # flow\nteardown: [{wait: 2 s}]",
                     "steps:\n  -\n    wait: 1 s\n  - set:\n      A: 1\nteardown:\n  - name: |\n      two\n      lines\n"
                     "    wait: 2 s"):
            with self.subTest(text=text):
                case = CaseText(text)
                one, two, end = *case.phases["steps"], *case.phases["teardown"]
                self.assertEqual(case.move("steps", 0, "steps", 1).phases["steps"], [two, one])
                self.assertEqual(case.move("teardown", 0, "steps", 1).phases,
                                 {"setup": [], "steps": [one, end, two], "teardown": []})
                self.assertEqual(case.replace("steps", 1, {"set": {"A": 2}}).phases["steps"][1], {"set": {"A": 2}})

    def test_random_edits_keep_every_other_step(self):
        """_checked compares the result of each edit, so a wrong one raises here."""
        random = Random(1)
        new = [{"wait": "3 ms"}, {"name": "x", "expect": {"P": {"min": 1.5}, "Q": "low"}, "timeout": "1 s"}]
        for path in SHIPPED_TESTS:
            case = CaseText(path.read_text(encoding="utf-8"))
            comments = case.text.count("#")
            for _ in range(25):
                phase, other = random.choice(PHASES), random.choice(PHASES)
                steps = case.phases[phase]
                index = random.randrange(len(steps)) if steps else 0
                edit = random.choice(("insert", "move", "replace")) if steps else "insert"
                if edit == "insert":
                    case = case.insert(phase, random.randint(0, len(steps)), random.choice(new))
                elif edit == "replace":
                    case = case.replace(phase, index, random.choice(new))
                else:
                    case = case.move(phase, index, other, random.randint(0, len(case.phases[other]) - (phase == other)))
                self.assertEqual({p: yaml.safe_load(case.text).get(p) or [] for p in PHASES}, case.phases)
            self.assertTrue(comments == 0 or "#" in case.text)


if __name__ == "__main__":
    unittest.main()
