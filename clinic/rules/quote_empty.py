"""Zero quantity reaches integer division in the demo quote service."""
import subprocess
import sys
from pathlib import Path

from clinic.rules.base import Repair, Rule, Text

SERVICE = "quote-service"
ROUTE = "/quote"
RELEASE = "demo-1"
ERROR_CODE = "QUOTE_DIVIDE_BY_ZERO"
TARGET = "demo_service/pricing.py"

BEFORE = """def unit_price_cents(total_cents: int, quantity: int) -> int:
    \"\"\"Return the unit price for a quote in whole cents.\"\"\"
    return total_cents // quantity
"""
AFTER = BEFORE.replace(
    "    return total_cents // quantity",
    '    if quantity <= 0:\n        raise ValueError("quantity must be positive")\n'
    "    return total_cents // quantity",
)

CONTRACT = """import json
import os
import sys
from pathlib import Path

sys.path.insert(0, str(Path.cwd()))
os.environ.pop("CODEMEDIC_URL", None)
from demo_service import api
from fastapi.testclient import TestClient

client = TestClient(api.app)
mode = sys.argv[1]
if mode == "baseline":
    response = client.get("/quote", params={"quantity": 0})
    assert response.status_code == 500, response.text
    assert response.json()["code"] == "QUOTE_DIVIDE_BY_ZERO", response.text
elif mode == "empty":
    response = client.get("/quote", params={"quantity": 0})
    assert response.status_code == 422, response.text
    assert response.json()["code"] == "INVALID_QUANTITY", response.text
else:
    results = []
    for quantity in (1, 2, 3, 20):
        response = client.get("/quote", params={"quantity": quantity, "total_cents": 1299})
        assert response.status_code == 200, response.text
        results.append(response.json())
    print(json.dumps(results))
"""

CHECKS = {
    "baseline_reproduces_fault": Text(
        "Eski kod sıfır adetle HTTP 500 hatası veriyor",
        "Original code returns HTTP 500 for zero quantity"),
    "candidate_handles_empty_quote": Text(
        "Önerilen kod sıfır adedi HTTP 422 ile reddediyor",
        "Proposed code rejects zero quantity with HTTP 422"),
    "positive_quotes_unchanged": Text(
        "Geçerli tekliflerin fiyatı aynı kalıyor",
        "Valid quotes retain the same price"),
}


def run_contract(root: Path, mode: str) -> str:
    result = subprocess.run(
        [sys.executable, "-IB", "-c", CONTRACT, mode],
        cwd=root, capture_output=True, text=True, timeout=10, check=True,
    )
    return result.stdout.strip()


def run_checks(root: Path) -> dict[str, bool]:
    """Reproduce the fault, apply the candidate, and compare valid quotes.

    Checks that ran before a failure keep their result; the rest stay False.
    """
    names = list(CHECKS)
    checks = dict.fromkeys(names, False)
    try:
        (root / TARGET).write_text(BEFORE, encoding="utf-8")
        run_contract(root, "baseline")
        checks[names[0]] = True
        expected = run_contract(root, "normal")
        (root / TARGET).write_text(AFTER, encoding="utf-8")
        run_contract(root, "empty")
        checks[names[1]] = True
        checks[names[2]] = expected == run_contract(root, "normal") != ""
    except (OSError, subprocess.SubprocessError):
        pass
    return checks


def matches(observation: dict, signals: dict) -> bool:
    return (
        "error" in signals
        and observation["service"] == SERVICE
        and observation["route"] == ROUTE
        and observation["release"] == RELEASE
        and any(log["level"] == "error" and log["code"] == ERROR_CODE for log in observation["logs"])
    )


RULE = Rule(
    id="quote-empty-v1",
    summary=Text(
        "Fiyat teklifi hesaplanırken istek sıfır adet içeriyordu. Kod, toplam fiyatı bu sayıya "
        "bölmeye çalışınca istek başarısız oldu.",
        "The quote request contained zero items. It failed because the calculation tried to "
        "divide the total price by zero."),
    basis=Text(
        "Aynı isteğin logu sıfıra bölme hatasını gösteriyor. Servis bu isteğe HTTP 500 döndürdü.",
        "The log on the same request shows a division-by-zero error. The service returned HTTP 500."),
    log_code=ERROR_CODE,
    log_message=Text("Teklifte belirtilen adet sıfırdı.", "Quote quantity was zero."),
    matches=matches,
    repair=Repair(
        target=TARGET,
        before=BEFORE,
        after=AFTER,
        context=("demo_service/api.py",),
        sources=("demo_service/__init__.py", "demo_service/api.py", TARGET),
        checks=CHECKS,
        run_checks=run_checks,
        pr_title="Handle empty quote quantities",
        pr_body=Text(
            "Sıfır adet, teklif servisinde tam sayı bölmesine ulaştı. Aday düzeltme bu girdi için "
            "HTTP 422 döndürüyor.",
            "A zero quantity reached integer division in the quote service. "
            "The candidate returns HTTP 422 for that input."),
    ),
)
