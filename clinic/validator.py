import subprocess
import sys
import time
from pathlib import Path
from tempfile import TemporaryDirectory

from clinic.queue import canonical_id, read_json, write_json
from clinic.repair import AFTER, BEFORE, CHECKS, FINGERPRINT, RULE_ID, TARGET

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


def run_contract(root: Path, mode: str) -> str:
    result = subprocess.run(
        [sys.executable, "-IB", "-c", CONTRACT, mode],
        cwd=root, capture_output=True, text=True, timeout=10, check=True,
    )
    return result.stdout.strip()


def validate() -> dict:
    start = time.perf_counter()
    checks = dict.fromkeys(CHECKS, False)
    try:
        source = Path(__file__).resolve().parents[1] / "demo_service"
        if (source / "pricing.py").read_text(encoding="utf-8") != BEFORE:
            raise ValueError("The built-in source differs from the registered repair.")
        with TemporaryDirectory() as directory:
            root = Path(directory)
            service = root / "demo_service"
            service.mkdir()
            for filename in ("__init__.py", "api.py"):
                (service / filename).write_bytes((source / filename).read_bytes())
            (root / TARGET).write_text(BEFORE, encoding="utf-8")
            run_contract(root, "baseline")
            checks[CHECKS[0]] = True
            expected = run_contract(root, "normal")
            (root / TARGET).write_text(AFTER, encoding="utf-8")
            run_contract(root, "empty")
            checks[CHECKS[1]] = True
            checks[CHECKS[2]] = expected == run_contract(root, "normal") != ""
        detail = "HTTP regression contract completed."
    except (OSError, ValueError, subprocess.SubprocessError) as error:
        detail = f"HTTP regression contract stopped ({type(error).__name__})."
    return {"checks": checks, "passed": all(checks.values()), "detail": detail,
            "elapsed_ms": round((time.perf_counter() - start) * 1000)}


def process_pending(queue: Path) -> None:
    for path in sorted(queue.glob("*.job.json")):
        job_id = path.name.removesuffix(".job.json")
        if not canonical_id(job_id):
            continue
        result_path = queue / f"{job_id}.result.json"
        if result_path.exists():
            continue
        try:
            job = read_json(path)
        except (OSError, ValueError):
            continue
        if job != {"job_id": job_id, "rule": RULE_ID, "fingerprint": FINGERPRINT}:
            continue
        write_json(result_path, {**job, **validate()})


def main() -> None:
    queue = Path(sys.argv[1])
    while True:
        process_pending(queue)
        time.sleep(0.4)


if __name__ == "__main__":
    main()
