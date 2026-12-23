"""Problems found in configuration files."""

from collections.abc import Sequence
from dataclasses import dataclass

ERROR = "error"
WARNING = "warning"
INFO = "info"


@dataclass(frozen=True)
class Issue:
    severity: str
    where: str  # for example "signals.FAN_OUT.pin"
    message: str

    def __str__(self) -> str:
        return f"{self.severity}: {self.where}: {self.message}"


class ConfigError(ValueError):
    """A configuration file cannot be used. issues lists every problem found."""

    def __init__(self, issues: Sequence[Issue]) -> None:
        super().__init__("\n".join(map(str, issues)))
        self.issues = tuple(issues)
