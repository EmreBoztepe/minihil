"""Edits the steps in the text of a test file and leaves the rest as it was written.

A YAML library would write the whole file again, in its own layout. Here only the lines of a changed
step change: comments, blank lines and the order of everything else stay, and version control shows a
small difference. A comment above a step belongs to the step and moves with it.
"""

from collections.abc import Callable
import re
from typing import Any

from .testcase import PHASES
from .yamltext import apply_edits, compose, inline, last_line, patch, whole

_Block = list[str]  # the lines of a step, with the comments above it


class CaseText:
    """The text of a test file and what it says. Every edit returns a new CaseText."""

    def __init__(self, text: str) -> None:
        """Raises ValueError if the text is not a YAML mapping with lists of steps; the steps may have errors."""
        self.text = text
        root, data = compose(text)
        self._nodes = {key.value: (key, value) for key, value in root.value}
        self.info: dict[str, Any] = data["test"] if isinstance(data.get("test"), dict) else {}
        self.phases: dict[str, list[Any]] = {phase: data.get(phase) or [] for phase in PHASES}
        for phase, steps in self.phases.items():
            if not isinstance(steps, list):
                raise ValueError(f"{phase} is not a list")
        self._lines = text.split("\n")

    # ---- Edits ----

    def with_info(self, key: str, value: str) -> "CaseText":
        """Change test.<key>, which must be there."""
        if self.info.get(key) == value:
            return self
        node, info = self._nodes["test"][1], {**self.info, key: value}
        return self._first_right((lambda: patch(node, self.info, info), lambda: whole(node, info)),
                                 info, self.phases)

    def replace(self, phase: str, index: int, step: dict) -> "CaseText":
        old = self.phases[phase][index]
        phases = {**self.phases, phase: [step if i == index else s for i, s in enumerate(self.phases[phase])]}
        if self._is_block(phase):
            node = self._nodes[phase][1].value[index]
            try:
                return self._first_right((lambda: patch(node, old, step),), self.info, phases)
            except ValueError:
                pass  # more than values changed: write the step anew
        blocks = self._blocks(phase)
        blocks[index] = blocks[index][: self._dash(phase, index)] + self._dump(phase, step)
        return self._arrange({phase: blocks}, phases)

    def with_name(self, phase: str, index: int, name: str) -> "CaseText":
        """Name a step, or take its name away if name is empty."""
        old = self.phases[phase][index]
        step = {**({"name": name} if name else {}), **{key: value for key, value in old.items() if key != "name"}}
        if name and "name" in old:
            step = {**old, "name": name}
        elif step != old and self._is_block(phase):
            blocks = self._blocks(phase)
            dash = self._dash(phase, index)
            block = _with_name_line(blocks[index][dash:], name)
            if block:
                blocks[index] = blocks[index][:dash] + block
                steps = [step if i == index else s for i, s in enumerate(self.phases[phase])]
                try:
                    return self._arrange({phase: blocks}, {**self.phases, phase: steps})
                except ValueError:
                    pass  # unusual layout: write the step anew
        return self.replace(phase, index, step)

    def insert(self, phase: str, index: int, step: dict) -> "CaseText":
        blocks, steps = self._blocks(phase), list(self.phases[phase])
        blocks.insert(index, self._dump(phase, step))
        steps.insert(index, step)
        return self._arrange({phase: blocks}, {**self.phases, phase: steps})

    def remove(self, phase: str, index: int) -> "CaseText":
        blocks, steps = self._blocks(phase), list(self.phases[phase])
        del blocks[index], steps[index]
        return self._arrange({phase: blocks}, {**self.phases, phase: steps})

    def move(self, phase: str, index: int, to_phase: str, to_index: int) -> "CaseText":
        """to_index counts without the moved step."""
        blocks = {name: self._blocks(name) for name in {phase, to_phase}}
        phases = {name: list(steps) for name, steps in self.phases.items()}
        block, step = blocks[phase].pop(index), phases[phase].pop(index)
        if self._indent(phase) != self._indent(to_phase):
            block = self._dump(to_phase, step)
        blocks[to_phase].insert(to_index, block)
        phases[to_phase].insert(to_index, step)
        return self._arrange(blocks, phases)

    # ---- Text of a phase ----

    def _is_block(self, phase: str) -> bool:
        """The phase is there, with one step below the other."""
        return bool(self.phases[phase]) and not self._nodes[phase][1].flow_style

    def _indent(self, phase: str) -> int:
        return self._nodes[phase][1].start_mark.column if self._is_block(phase) else 2

    def _blocks(self, phase: str) -> list[_Block]:
        if not self._is_block(phase):
            return [self._dump(phase, step) for step in self.phases[phase]]
        key, sequence = self._nodes[phase]
        ends = [key.start_mark.line] + [last_line(node, self._lines) for node in sequence.value]
        return [self._lines[start + 1 : end + 1] for start, end in zip(ends, ends[1:])]

    def _dash(self, phase: str, index: int) -> int:
        """Number of lines above the step itself in its block."""
        if not self._is_block(phase):
            return 0
        for number, line in enumerate(self._blocks(phase)[index]):
            if line.strip() and not line.lstrip().startswith("#"):
                return number
        return 0

    def _dump(self, phase: str, step: Any) -> _Block:
        lines = []
        for key, value in step.items() if isinstance(step, dict) else ():
            if isinstance(value, dict) and len(value) > 1 and any(isinstance(v, dict) for v in value.values()):
                lines += [f"{inline(key)}:", *(f"  {inline(name)}: {inline(v)}" for name, v in value.items())]
            else:
                lines.append(f"{inline(key)}: {inline(value)}")
        lines = lines or [inline(step)]
        return [" " * self._indent(phase) + ("  " if number else "- ") + line for number, line in enumerate(lines)]

    def _arrange(self, changed: dict[str, list[_Block]], phases: dict[str, list[Any]]) -> "CaseText":
        edits = []
        for phase, blocks in changed.items():
            for block in blocks[:1]:
                while len(block) > 1 and not block[0].strip():
                    del block[0]  # no blank line under the key
            body = [line for block in blocks for line in block]
            start, end, key, before, after = self._place(phase)
            if blocks:
                edits.append((start, end, [*before, key, *body, *after]))
            elif phase == "steps":
                edits.append((start, end, [*before, "steps: []", *after]))
            elif start != end:  # an empty setup or teardown goes with the blank line above it
                blank = start > 0 and not self._lines[start - 1].strip()
                edits.append((start - blank, end, []))
        lines = list(self._lines)
        for start, end, new in sorted(edits, key=lambda edit: edit[:2], reverse=True):
            lines[start:end] = new
        return self._checked("\n".join(lines), self.info, phases)

    def _place(self, phase: str) -> tuple[int, int, str, _Block, _Block]:
        """Lines of a phase that is there, or where a new one goes; its first line; blank lines around it."""
        if phase in self._nodes:
            key, value = self._nodes[phase]
            line = key.start_mark.line
            first = self._lines[line] if self._is_block(phase) else f"{phase}:"
            return line, last_line(value, self._lines) + 1, first, [], []
        if phase == "setup" and "steps" in self._nodes:
            line = self._nodes["steps"][0].start_mark.line
            while line and self._lines[line - 1].startswith("#"):
                line -= 1  # the comment about steps stays with steps
            return line, line, f"{phase}:", [], [""]
        ends = [last_line(value, self._lines) for _, value in self._nodes.values()]
        if phase == "teardown" and "steps" in self._nodes:
            ends = [last_line(self._nodes["steps"][1], self._lines)]
        line = max(ends) + 1
        return line, line, f"{phase}:", [""], []

    # ---- Checks ----

    def _first_right(self, attempts: tuple[Callable, ...], info: dict, phases: dict) -> "CaseText":
        """Apply the first list of (start, end, text) edits that leads to the expected content."""
        for attempt in attempts:
            edits = attempt()
            if edits is None:
                continue
            try:
                return self._checked(apply_edits(self.text, edits), info, phases)
            except ValueError:
                continue
        raise ValueError("this part can only be changed as text")

    @staticmethod
    def _checked(text: str, info: dict, phases: dict) -> "CaseText":
        """No edit may ever change anything else, whatever unusual YAML the file uses."""
        result = CaseText(text)
        if result.info != info or result.phases != phases:
            raise ValueError("this file can only be changed as text")
        return result


def _with_name_line(block: _Block, name: str) -> _Block | None:
    """Add a first line with the name to a step, or remove that line. None if the step is not written so."""
    dash = re.match(r" *- +", block[0])
    if dash is None:
        return None
    width = dash.end()
    if name:
        return [f"{dash[0]}name: {inline(name)}", " " * width + block[0][width:], *block[1:]]
    if len(block) > 1 and block[0][width:].startswith("name:") and block[1][:width].isspace():
        return [dash[0] + block[1][width:], *block[2:]]
    return None
