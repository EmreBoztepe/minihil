"""Small changes in the text of a YAML file that leave everything else as it was written."""

from typing import Any

import yaml

Edit = tuple[int, int, str]  # start and end in the text, and what comes there


def compose(text: str) -> tuple[yaml.MappingNode, dict[str, Any]]:
    """The nodes and the content of a file. Raises ValueError if it is not a YAML mapping in block style."""
    try:
        root = yaml.compose(text, Loader=yaml.SafeLoader)
        data = yaml.safe_load(text)
    except yaml.YAMLError as error:
        raise ValueError(str(error)) from None
    if not isinstance(data, dict) or root.flow_style:
        raise ValueError("not a mapping in block style")
    return root, data


def apply_edits(text: str, edits: list[Edit]) -> str:
    for start, end, new in sorted(edits, reverse=True):
        text = text[:start] + new + text[end:]
    return text


def last_line(node: yaml.Node, lines: list[str]) -> int:
    while isinstance(node, yaml.CollectionNode) and not node.flow_style and node.value:
        last = node.value[-1]
        node = last[1] if isinstance(last, tuple) else last
    line = node.end_mark.line
    while line > node.start_mark.line and (line >= len(lines) or not lines[line].strip()
                                           or node.end_mark.line == line and node.end_mark.column == 0):
        line -= 1  # a block scalar ends where the next token begins
    return line


def patch(node: yaml.Node, old: Any, new: Any) -> list[Edit] | None:
    """Replace only the values that differ. None: the structure differs, or the place cannot be written."""
    if old == new:
        return []
    if isinstance(node, yaml.MappingNode) and isinstance(old, dict) and isinstance(new, dict) and (
            list(old) == list(new) and len(node.value) == len(old)):
        edits = []
        for (_, value), key in zip(node.value, new):
            part = patch(value, old[key], new[key])
            if part is None:
                break
            edits += part
        else:
            return edits
    return whole(node, new)


def whole(node: yaml.Node, new: Any) -> list[Edit] | None:
    start, end = node.start_mark.index, node.end_mark.index
    if start == end or isinstance(node, yaml.CollectionNode) and not node.flow_style:
        return None
    return [(start, end, inline(new))]


def inline(value: Any) -> str:
    text = yaml.safe_dump(value, default_flow_style=True, sort_keys=False, allow_unicode=True, width=1000)
    return text.removesuffix("...\n").rstrip("\n")
