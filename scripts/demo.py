import argparse
import os
import time

import httpx

from scripts.demo_text import translate


def run(client: httpx.Client, clinic: str, service: str, review_key: str, approve: bool,
        dashboard_url: str, language: str) -> None:
    def message(key, **values):
        return translate(language, key, **values)

    def fetch(path, *, method="GET", **options):
        response = client.request(method, f"{clinic}{path}", **options)
        response.raise_for_status()
        return response.json()

    def quote(quantity, expected):
        response = client.get(f"{service}/quote", params={"quantity": quantity})
        telemetry = response.headers.get("X-Telemetry", "—")
        if response.status_code != expected or telemetry != "accepted":
            raise RuntimeError(message("quote_error", quantity=quantity, expected=expected,
                                       received=response.status_code, telemetry=telemetry))
        return response.headers["X-Trace-ID"]

    fetch("/health")
    for _ in range(14):
        quote(2, 200)
    print(message("warmup"))
    started = time.perf_counter()
    trace_ids = {quote(0, 500) for _ in range(2)}
    samples = fetch("/api/dashboard")["observations"]
    incidents = {event["incident_id"] for event in samples if event["trace_id"] in trace_ids}
    if len(incidents) != 1 or None in incidents:
        raise RuntimeError(message("ungrouped"))
    incident_id = incidents.pop()
    path = f"/api/incidents/{incident_id}"
    incident = fetch(path)
    if not incident["root_cause"] or incident["state"] != "open":
        raise RuntimeError(message("missing_cause"))
    detection_ms = f"{(time.perf_counter() - started) * 1000:.1f}"
    if language == "tr":
        detection_ms = detection_ms.replace(".", ",")
    print(message("incident", incident=incident_id, count=incident["anomaly_count"], ms=detection_ms))
    print(message("cause"))
    for _ in range(3):
        quote(2, 200)
    if fetch(path)["state"] != "recovered":
        raise RuntimeError(message("no_recovery"))
    print(message("recovery"))

    headers = {"X-Review-Key": review_key}
    fetch(f"{path}/proposal", method="POST", headers=headers)
    deadline = time.monotonic() + 50
    while time.monotonic() < deadline:
        proposal = fetch(path)["proposal"]
        validation = proposal["validation"]
        if validation["state"] == "passed":
            for name, passed in validation["checks"].items():
                result = message("passed" if passed else "failed")
                print(f"  {result} · {message(name)}")
            print(message("elapsed", ms=validation["elapsed_ms"]))
            if approve:
                fetch(f"{path}/decision", method="POST", headers=headers, json={"action": "approve"})
                print(message("approved"))
            else:
                print(message("awaiting"))
            print(message("dashboard", url=f"{dashboard_url.rstrip('/')}/#incidents"))
            return
        if validation["state"] != "pending":
            raise RuntimeError(message("test_failure", state=message(validation["state"])))
        time.sleep(0.5)
    raise RuntimeError(message("timeout"))


def main():
    parser = argparse.ArgumentParser(description="CodeMedic AI örnek arıza demosu.")
    parser.add_argument("--clinic", default="http://127.0.0.1:8765")
    parser.add_argument("--service", default="http://127.0.0.1:8766")
    parser.add_argument("--dashboard-url", help="Demo sonunda gösterilen panel adresi.")
    parser.add_argument("--approve", action="store_true", help="Düzeltme için inceleme onayı kaydet.")
    parser.add_argument("--lang", choices=("tr", "en"), default="tr", help="Çıktı dili / output language.")
    args = parser.parse_args()
    with httpx.Client(timeout=8, trust_env=False) as client:
        try:
            run(client, args.clinic.rstrip("/"), args.service.rstrip("/"),
                os.getenv("CODEMEDIC_REVIEW_KEY", "local-demo-review"), args.approve,
                args.dashboard_url or args.clinic, args.lang)
        except httpx.HTTPStatusError as error:
            failure = translate(args.lang, "http_error", status=error.response.status_code)
        except httpx.RequestError:
            failure = translate(args.lang, "network_error")
        except RuntimeError as error:
            failure = str(error)
        else:
            return
    parser.exit(1, translate(args.lang, "error", message=failure) + "\n")


if __name__ == "__main__":
    main()
