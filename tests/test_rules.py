from dataclasses import replace

import pytest

from clinic import rules
from clinic.rules.base import Repair, Rule, RuleError, Text, read_source

TEXT = Text("tr", "en")


def make_rule(rule_id, *, priority=100, matches=lambda observation, signals: True, repair=None):
    return Rule(rule_id, TEXT, TEXT, "CODE", matches, repair=repair, priority=priority)


def make_repair(target="pkg/a.py", sources=("pkg/a.py",), checks=None):
    return Repair(target, "before\n", "after\n", (), sources,
                  {"check": TEXT} if checks is None else checks,
                  lambda root: {"check": True}, "title", TEXT)


def test_registry_rejects_invalid_rules():
    with pytest.raises(RuleError):
        rules.build_registry([make_rule("same"), make_rule("same")])
    with pytest.raises(RuleError):
        rules.build_registry([make_rule("x", repair=make_repair(sources=("pkg/other.py",)))])
    with pytest.raises(RuleError):
        rules.build_registry([make_rule("x", repair=make_repair(checks={}))])


def test_diagnose_prefers_priority_then_id(monkeypatch):
    monkeypatch.setattr(rules, "_REGISTRY", rules.build_registry(
        [make_rule("a"), make_rule("b", priority=10)]))
    assert rules.diagnose({}, {}).id == "b"
    monkeypatch.setattr(rules, "_REGISTRY", rules.build_registry([make_rule("b"), make_rule("a")]))
    assert rules.diagnose({}, {}).id == "a"
    monkeypatch.setattr(rules, "_REGISTRY", rules.build_registry(
        [make_rule("a", matches=lambda observation, signals: False)]))
    assert rules.diagnose({}, {}) is None


def test_rule_without_repair_has_no_fingerprint():
    rule = make_rule("plain")
    assert rule.fingerprint is None
    assert rule.diff is None


QUOTE_FINGERPRINT = "ca273f5abd51495881732cfb53a1cf47aa87c2f3d89db08d0bd352aed8acb844"


def test_quote_rule_keeps_fingerprint():
    assert rules.get("quote-empty-v1").fingerprint == QUOTE_FINGERPRINT


def test_quote_rule_diff_matches_previous():
    diff = rules.get("quote-empty-v1").diff
    assert "--- a/demo_service/pricing.py" in diff
    assert "+    if quantity <= 0:" in diff


def test_registry_discovers_both_rules():
    assert {rule.id for rule in rules.all_rules()} == {"quote-empty-v1", "upstream-timeout-v1"}


def test_upstream_rule_matches_any_service():
    observation = {"service": "billing", "route": "/charge", "release": "v7", "status_code": 500,
                   "logs": [{"level": "error", "code": "UPSTREAM_TIMEOUT", "message": "late"}]}
    signal = {"error": {"observed": 1, "expected": 0.0, "z": 20.0}}
    assert rules.diagnose(observation, signal).id == "upstream-timeout-v1"
    assert rules.diagnose(observation, {}) is None


def test_quote_rule_checks_pass_in_temp_copy(tmp_path):
    repair = rules.get("quote-empty-v1").repair
    for path in repair.sources:
        (tmp_path / path).parent.mkdir(parents=True, exist_ok=True)
        (tmp_path / path).write_text(read_source(path), encoding="utf-8")
    assert repair.run_checks(tmp_path) == dict.fromkeys(repair.checks, True)


def test_registry_rejects_missing_files():
    repair = replace(rules.get("quote-empty-v1").repair, context=("demo_service/missing.py",))
    with pytest.raises(RuleError, match="missing.py"):
        rules.build_registry([make_rule("x", repair=repair)])


def test_diagnose_skips_rule_that_raises(monkeypatch):
    def broken(observation, signals):
        raise KeyError("logs")
    monkeypatch.setattr(rules, "_REGISTRY", rules.build_registry(
        [make_rule("a", matches=broken), make_rule("b")]))
    assert rules.diagnose({}, {}).id == "b"
