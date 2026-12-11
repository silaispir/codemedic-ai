import sys
import time
from pathlib import Path
from tempfile import TemporaryDirectory

from clinic import rules
from clinic.queue import canonical_id, read_json, write_json
from clinic.rules.base import PROJECT_ROOT, Rule


def validate(rule: Rule) -> dict:
    """Run a registered repair's checks on a temporary copy of its sources."""
    start = time.perf_counter()
    repair = rule.repair
    checks = dict.fromkeys(repair.checks, False)
    try:
        if (PROJECT_ROOT / repair.target).read_text(encoding="utf-8") != repair.before:
            raise ValueError("The built-in source differs from the registered repair.")
        with TemporaryDirectory() as directory:
            root = Path(directory)
            for path in repair.sources:
                (root / path).parent.mkdir(parents=True, exist_ok=True)
                (root / path).write_bytes((PROJECT_ROOT / path).read_bytes())
            outcome = repair.run_checks(root)
        if not isinstance(outcome, dict):
            raise TypeError("run_checks must return a dict of check results.")
        checks.update({name: outcome.get(name) is True for name in checks})
        detail = ("HTTP regression contract completed." if all(checks.values())
                  else "HTTP regression contract stopped (a check failed).")
    except Exception as error:  # a faulty rule must not stop the worker loop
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
        rule = rules.get(job.get("rule")) if isinstance(job.get("rule"), str) else None
        if rule is None or rule.repair is None:
            continue
        if job != {"job_id": job_id, "rule": rule.id, "fingerprint": rule.fingerprint}:
            continue
        write_json(result_path, {**job, **validate(rule)})


def main() -> None:
    queue = Path(sys.argv[1])
    while True:
        process_pending(queue)
        time.sleep(0.4)


if __name__ == "__main__":
    main()
