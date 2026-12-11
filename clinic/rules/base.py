import hashlib
from dataclasses import dataclass
from difflib import unified_diff
from functools import cached_property
from pathlib import Path
from typing import Callable

PROJECT_ROOT = Path(__file__).resolve().parents[2]


class RuleError(Exception):
    """A rule module is invalid or conflicts with another rule."""


@dataclass(frozen=True)
class Text:
    tr: str
    en: str

    def as_dict(self) -> dict[str, str]:
        return {"tr": self.tr, "en": self.en}


@dataclass(frozen=True)
class Repair:
    target: str
    before: str
    after: str
    context: tuple[str, ...]
    sources: tuple[str, ...]
    checks: dict[str, Text]
    run_checks: Callable[[Path], dict[str, bool]]
    pr_title: str
    pr_body: Text


@dataclass(frozen=True)
class Rule:
    id: str
    summary: Text
    basis: Text
    log_code: str
    matches: Callable[[dict, dict], bool]
    log_message: Text | None = None
    repair: Repair | None = None
    priority: int = 100

    @cached_property
    def fingerprint(self) -> str | None:
        if self.repair is None:
            return None
        context = (read_source(path) for path in self.repair.context)
        parts = (self.id, self.repair.before, self.repair.after, *context)
        return hashlib.sha256("\0".join(parts).encode()).hexdigest()

    @cached_property
    def diff(self) -> str | None:
        if self.repair is None:
            return None
        repair = self.repair
        return "".join(unified_diff(
            repair.before.splitlines(keepends=True), repair.after.splitlines(keepends=True),
            fromfile=f"a/{repair.target}", tofile=f"b/{repair.target}",
        ))


def read_source(path: str) -> str:
    return (PROJECT_ROOT / path).read_text(encoding="utf-8")
