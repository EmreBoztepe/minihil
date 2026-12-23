"""Hardware descriptions and ECU profiles (YAML): schemas, validation, scaling."""

from .issues import ConfigError, Issue
from .plan import BoundSignal, Plan, build_plan, load_plan

__all__ = ["BoundSignal", "ConfigError", "Issue", "Plan", "build_plan", "load_plan"]
