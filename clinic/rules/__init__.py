"""Registry of diagnosis rules and their optional repairs.

Each module in this package (other than ``base``) defines ``RULE``. Rules are
part of the image: the validator never receives rule code through its queue.
"""
import importlib
import logging
import pkgutil
from typing import Iterable

from clinic.rules.base import PROJECT_ROOT, Repair, Rule, RuleError, Text

logger = logging.getLogger(__name__)

__all__ = ["Repair", "Rule", "RuleError", "Text", "all_rules", "build_registry", "diagnose", "get"]


def build_registry(candidates: Iterable[Rule]) -> dict[str, Rule]:
    registry = {}
    for rule in candidates:
        if not isinstance(rule, Rule):
            raise RuleError(f"Expected a Rule, got {type(rule).__name__}.")
        if rule.id in registry:
            raise RuleError(f"Duplicate rule id: {rule.id}")
        repair = rule.repair
        if repair is not None:
            if repair.target not in repair.sources:
                raise RuleError(f"{rule.id}: repair target {repair.target} is not in sources.")
            if not repair.checks:
                raise RuleError(f"{rule.id}: a repair needs at least one check.")
            for path in (repair.target, *repair.context, *repair.sources):
                if not (PROJECT_ROOT / path).is_file():
                    raise RuleError(f"{rule.id}: {path} is not present in this image.")
        registry[rule.id] = rule
    return registry


def discover() -> dict[str, Rule]:
    modules = (importlib.import_module(f"{__name__}.{info.name}")
               for info in pkgutil.iter_modules(__path__) if info.name != "base")
    found = []
    for module in modules:
        if not hasattr(module, "RULE"):
            raise RuleError(f"{module.__name__} does not define RULE.")
        found.append(module.RULE)
    return build_registry(found)


_REGISTRY: dict[str, Rule] = discover()


def all_rules() -> tuple[Rule, ...]:
    return tuple(sorted(_REGISTRY.values(), key=lambda rule: (rule.priority, rule.id)))


def get(rule_id: str) -> Rule | None:
    return _REGISTRY.get(rule_id)


def diagnose(observation: dict, signals: dict) -> Rule | None:
    for rule in all_rules():
        try:
            if rule.matches(observation, signals):
                return rule
        except Exception:  # one faulty rule must not stop ingestion for every service
            logger.exception("Rule %s failed while matching; skipping it.", rule.id)
    return None
