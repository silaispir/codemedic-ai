import hashlib
from difflib import unified_diff
from pathlib import Path

RULE_ID = "quote-empty-v1"
TARGET = "demo_service/pricing.py"
ADAPTER = "demo_service/api.py"
SERVICE = "quote-service"
ROUTE = "/quote"
RELEASE = "demo-1"
ERROR_CODE = "QUOTE_DIVIDE_BY_ZERO"

BEFORE = """def unit_price_cents(total_cents: int, quantity: int) -> int:
    \"\"\"Return the unit price for a quote in whole cents.\"\"\"
    return total_cents // quantity
"""
AFTER = BEFORE.replace(
    "    return total_cents // quantity",
    '    if quantity <= 0:\n        raise ValueError("quantity must be positive")\n'
    "    return total_cents // quantity",
)
ADAPTER_SOURCE = (Path(__file__).resolve().parents[1] / ADAPTER).read_text(encoding="utf-8")
FINGERPRINT = hashlib.sha256("\0".join((RULE_ID, BEFORE, AFTER, ADAPTER_SOURCE)).encode()).hexdigest()
DIFF = "".join(unified_diff(
    BEFORE.splitlines(keepends=True), AFTER.splitlines(keepends=True),
    fromfile=f"a/{TARGET}", tofile=f"b/{TARGET}",
))
CHECKS = ("baseline_reproduces_fault", "candidate_handles_empty_quote", "positive_quotes_unchanged")


def correlate(observation: dict, signals: dict) -> bool:
    return (
        "error" in signals
        and observation["service"] == SERVICE
        and observation["route"] == ROUTE
        and observation["release"] == RELEASE
        and any(log["level"] == "error" and log["code"] == ERROR_CODE for log in observation["logs"])
    )
