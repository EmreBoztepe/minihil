"""Strict YAML loading into pydantic models."""

from pathlib import Path
from typing import Annotated, Any, TypeVar

from pydantic import BaseModel, ConfigDict, Field, ValidationError
import yaml

from ..protocol import CHANNEL_TYPE_NAMES
from .issues import ERROR, ConfigError, Issue

# Strict, because YAML reads a bare on/off/yes/no as a boolean, which would pass for 1 or 0.
Number = Annotated[float, Field(strict=True, allow_inf_nan=False)]
Integer = Annotated[int, Field(strict=True)]


class Model(BaseModel):
    """Base of every schema: unknown keys are errors, so that a typo cannot go unnoticed."""

    model_config = ConfigDict(extra="forbid", frozen=True)


ModelT = TypeVar("ModelT", bound=Model)


class _UniqueKeyLoader(yaml.SafeLoader):
    """PyYAML silently keeps the last of two equal keys: a signal would disappear."""

    def construct_mapping(self, node: yaml.MappingNode, deep: bool = False) -> dict:
        seen = set()
        for key, _ in node.value:
            if isinstance(key, yaml.ScalarNode):
                if key.value in seen:
                    raise yaml.constructor.ConstructorError(None, None, f"duplicate key {key.value!r}", key.start_mark)
                seen.add(key.value)
        return super().construct_mapping(node, deep)


def _where(location: tuple[int | str, ...]) -> str:
    parts = list(location)
    # pydantic inserts the channel type it picked for a signal: signals.NAME.dac_out.pin
    if len(parts) > 2 and parts[0] == "signals" and parts[2] in CHANNEL_TYPE_NAMES.values():
        del parts[2]
    return ".".join(map(str, parts)) or "file"


def _message(error: Any) -> str:
    if error["type"] == "extra_forbidden":
        return "unknown key"
    if error["type"] == "missing":
        return "missing"
    if error["type"] == "union_tag_not_found":
        return "type is missing"
    if error["type"] == "union_tag_invalid":
        return f"unknown type {error['ctx']['tag']!r}, expected one of {', '.join(CHANNEL_TYPE_NAMES.values())}"
    message = error["msg"].removeprefix("Value error, ")
    value = error["input"]
    return message if isinstance(value, (dict, list, Model)) else f"{message}, got {value!r}"


def load_model(path: Path, model: type[ModelT], text: str | None = None) -> ModelT:
    """Read a YAML file into model. Raises ConfigError listing every schema violation.

    text replaces the content of the file, for example while it is being edited.
    """
    try:
        data = yaml.load(path.read_text(encoding="utf-8") if text is None else text, Loader=_UniqueKeyLoader)
    except (OSError, UnicodeDecodeError) as error:
        raise ConfigError([Issue(ERROR, str(path), f"cannot read: {error}")]) from None
    except yaml.YAMLError as error:
        mark = getattr(error, "problem_mark", None)
        where = f"{path}:{mark.line + 1}" if mark else str(path)
        raise ConfigError([Issue(ERROR, where, getattr(error, "problem", None) or str(error))]) from None
    return parse_model(data, model)


def parse_model(data: Any, model: type[ModelT]) -> ModelT:
    try:
        return model.model_validate(data)
    except ValidationError as error:
        raise ConfigError([Issue(ERROR, _where(e["loc"]), _message(e)) for e in error.errors()]) from None
