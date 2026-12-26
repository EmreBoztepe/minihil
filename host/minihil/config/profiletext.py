"""Edits the signals and front ends in the text of a profile and leaves the rest as it was written.

Like casetext.py for test files. A comment after a blank line is a headline over what follows: it stays
where it is when signals move or go. A comment directly below another signal belongs to the next one.
A comment that moves directly below a headline becomes a part of it.
"""

from typing import Any

import yaml

from .yamltext import apply_edits, compose, inline, last_line, patch

SIGNALS, FRONT_ENDS = "signals", "front_ends"
_Lines = list[str]


class ProfileText:
    """The text of a profile and what it says. Every edit returns a new ProfileText."""

    def __init__(self, text: str) -> None:
        """Raises ValueError if the text is not a YAML mapping with named signals; these may have errors."""
        self.text = text
        root, data = compose(text)
        self._nodes = {key.value: (key, value) for key, value in root.value}
        self.info: dict[str, Any] = data["profile"] if isinstance(data.get("profile"), dict) else {}
        self.sections: dict[str, dict[str, Any]] = {name: data.get(name) or {} for name in (FRONT_ENDS, SIGNALS)}
        self._rest = {key: value for key, value in data.items() if key not in ("profile", *self.sections)}
        for name, entries in self.sections.items():
            if not isinstance(entries, dict):
                raise ValueError(f"{name} is not a mapping")
            if entries and len(self._nodes[name][1].value) != len(entries):
                raise ValueError(f"{name} has the same name twice")
        self._lines = text.split("\n")

    @property
    def signals(self) -> dict[str, Any]:
        return self.sections[SIGNALS]

    @property
    def front_ends(self) -> dict[str, Any]:
        return self.sections[FRONT_ENDS]

    @property
    def unmapped(self) -> list[str]:
        """The ECU pins without a channel as lines of text."""
        entries = self._rest.get("unmapped")
        return [f"{', '.join(map(str, entry.get('pins') or []))}: {entry.get('reason', '')}"
                for entry in (entries if isinstance(entries, list) else []) if isinstance(entry, dict)]

    # ---- Edits ----

    def with_info(self, key: str, value: str) -> "ProfileText":
        """Change profile.<key>, which must be there."""
        info = {**self.info, key: value}
        edits = patch(self._nodes["profile"][1], self.info, info) if key in self.info else None
        if edits is None:
            raise ValueError("this part can only be changed as text")
        return self._checked(apply_edits(self.text, edits), info, self.sections)

    def replace(self, section: str, name: str, fields: dict[str, Any]) -> "ProfileText":
        old = self.sections[section][name]
        if fields == old:
            return self
        sections = self._with(section, {**self.sections[section], name: fields})
        for attempt in (self._patched, self._patched_block):
            text = attempt(section, name, fields)
            try:
                if text is not None:
                    return self._checked(text, self.info, sections)
            except ValueError:
                pass  # unusual layout: write the entry anew
        leads, bodies = self._slots(section)
        index = list(self.sections[section]).index(name)
        comments = [line for line in bodies[index] if line.strip().startswith("#")] if self._is_block(section) else []
        bodies[index] = [*comments, self._dump(section, name, fields)]
        return self._arrange(section, leads, bodies, sections)

    def rename(self, section: str, name: str, new: str) -> "ProfileText":
        """Also changes the signals that use a renamed front end."""
        if new == name:
            return self
        if new in self.sections[section]:
            raise ValueError(f"{new} is already used")
        key = next(key for key, _ in self._nodes[section][1].value if key.value == name)
        edits = [(key.start_mark.index, key.end_mark.index, inline(new))]
        sections = self._with(section, {new if key == name else key: value
                                        for key, value in self.sections[section].items()})
        if section == FRONT_ENDS:
            for signal, fields in self.signals.items():
                if isinstance(fields, dict) and fields.get("front_end") == name:
                    changed = {**fields, "front_end": new}
                    edits += patch(self._node(SIGNALS, signal), fields, changed) or []
                    sections[SIGNALS] = {**sections[SIGNALS], signal: changed}
        return self._checked(apply_edits(self.text, edits), self.info, sections)

    def insert(self, section: str, name: str, fields: dict[str, Any], after: str | None = None) -> "ProfileText":
        """Add an entry below another one, or at the end."""
        entries = list(self.sections[section].items())
        if name in self.sections[section]:
            raise ValueError(f"{name} is already used")
        index = list(self.sections[section]).index(after) + 1 if after else len(entries)
        leads, bodies = self._slots(section)
        leads.insert(index, [])
        bodies.insert(index, [self._dump(section, name, fields)])
        entries.insert(index, (name, fields))
        return self._arrange(section, leads, bodies, self._with(section, dict(entries)))

    def remove(self, section: str, name: str) -> "ProfileText":
        entries = dict(self.sections[section])
        index = list(entries).index(name)
        del entries[name]
        leads, bodies = self._slots(section)
        lead = leads.pop(index)
        del bodies[index]
        if index < len(leads):
            if lead and leads[index] and not lead[-1].strip() and not leads[index][0].strip():
                del lead[-1]  # one blank line is enough
            leads[index] = lead + leads[index]
        elif any(line.strip() for line in lead):
            leads.append(lead)
        return self._arrange(section, leads, bodies, self._with(section, entries))

    def move(self, section: str, name: str, other: str) -> "ProfileText":
        """Put an entry in the place of another one, which makes room towards the old place."""
        entries = list(self.sections[section].items())
        names = [key for key, _ in entries]
        start, end = names.index(name), names.index(other)
        leads, bodies = self._slots(section)
        entries.insert(end, entries.pop(start))
        bodies.insert(end, bodies.pop(start))
        return self._arrange(section, leads, bodies, self._with(section, dict(entries)))

    def _with(self, section: str, entries: dict[str, Any]) -> dict[str, dict[str, Any]]:
        return {**self.sections, section: entries}

    # ---- Text of an entry ----

    def _node(self, section: str, name: str) -> yaml.Node:
        return next(value for key, value in self._nodes[section][1].value if key.value == name)

    def _patched(self, section: str, name: str, fields: dict[str, Any]) -> str | None:
        edits = patch(self._node(section, name), self.sections[section][name], fields)
        return None if edits is None else apply_edits(self.text, edits)

    def _patched_block(self, section: str, name: str, fields: dict[str, Any]) -> str | None:
        """Fields below each other: change values, then take away and add whole lines."""
        old, node = self.sections[section][name], self._node(section, name)
        if not isinstance(old, dict) or not isinstance(node, yaml.MappingNode) or node.flow_style:
            return None
        edits = patch(node, old, {key: fields.get(key, value) for key, value in old.items()})
        if edits is None:
            return None
        text = ProfileText(apply_edits(self.text, edits))
        node, lines = text._node(section, name), text._lines
        end = last_line(node, lines) + 1
        added = [" " * node.start_mark.column + f"{inline(key)}: {inline(value)}"
                 for key, value in fields.items() if key not in old]
        gone = {line for key, value in node.value if key.value not in fields
                for line in range(key.start_mark.line, last_line(value, lines) + 1)}
        return "\n".join([line for number, line in enumerate(lines[:end]) if number not in gone] + added + lines[end:])

    def _dump(self, section: str, name: str, fields: Any) -> str:
        indent = self._nodes[section][1].start_mark.column if self._is_block(section) else 2
        return " " * indent + f"{inline(name)}: {inline(fields)}"

    # ---- Text of a section ----

    def _is_block(self, section: str) -> bool:
        """The section is there, with one entry below the other."""
        return bool(self.sections[section]) and not self._nodes[section][1].flow_style

    def _slots(self, section: str) -> tuple[list[_Lines], list[_Lines]]:
        """The headlines above the entries, and the entries with their own comments."""
        entries = self.sections[section]
        if not self._is_block(section):
            return [[] for _ in entries], [[self._dump(section, name, fields)] for name, fields in entries.items()]
        key, mapping = self._nodes[section]
        leads, bodies = [], []
        end = key.start_mark.line + 1
        for name, value in mapping.value:
            start, last = name.start_mark.line, last_line(value, self._lines) + 1
            own = bool(bodies) and all(line.strip() for line in self._lines[end:start])
            leads.append([] if own else self._lines[end:start])
            bodies.append(self._lines[end if own else start : last])
            end = last
        return leads, bodies

    def _arrange(self, section: str, leads: list[_Lines], bodies: list[_Lines], sections: dict) -> "ProfileText":
        start, end, key, after = self._place(section)
        slots = [line for number, lead in enumerate(leads) for line in (*lead, *(bodies[number : number + 1] or [[]])[0])]
        lines = [key if bodies else f"{section}: {{}}", *slots, *after]
        return self._checked("\n".join([*self._lines[:start], *lines, *self._lines[end:]]), self.info, sections)

    def _place(self, section: str) -> tuple[int, int, str, _Lines]:
        """Lines of a section that is there, or where a new one goes; its first line; a blank line below it."""
        if section in self._nodes:
            key, value = self._nodes[section]
            line = key.start_mark.line
            first = self._lines[line] if self._is_block(section) else f"{section}:"
            return line, last_line(value, self._lines) + 1, first, []
        if SIGNALS in self._nodes:
            line = self._nodes[SIGNALS][0].start_mark.line
            while line and self._lines[line - 1].startswith("#"):
                line -= 1  # the comment about the signals stays with them
            return line, line, f"{section}:", [""]
        end = max(last_line(value, self._lines) for _, value in self._nodes.values()) + 1
        return end, end, f"{section}:", []

    def _checked(self, text: str, info: dict, sections: dict) -> "ProfileText":
        """No edit may ever change anything else, whatever unusual YAML the file uses."""
        result = ProfileText(text)
        same_order = all(list(result.sections[name]) == list(entries) for name, entries in sections.items())
        if (result.info, result.sections, result._rest) != (info, sections, self._rest) or not same_order:
            raise ValueError("this file can only be changed as text")
        return result
