import argparse
import os
import time

import httpx


def run(client: httpx.Client, clinic: str, service: str, review_key: str, approve: bool,
        dashboard_url: str) -> None:
    def fetch(path, *, method="GET", **options):
        response = client.request(method, f"{clinic}{path}", **options)
        response.raise_for_status()
        return response.json()

    def quote(quantity, expected):
        response = client.get(f"{service}/quote", params={"quantity": quantity})
        if response.status_code != expected or response.headers.get("X-Telemetry") != "accepted":
            raise RuntimeError(f"Quote {quantity}: expected HTTP {expected} with accepted telemetry, "
                               f"received HTTP {response.status_code} ({response.headers.get('X-Telemetry')}).")
        return response.headers["X-Trace-ID"]

    fetch("/health")
    for _ in range(14):
        quote(2, 200)
    print("Warm-up: 14 successful HTTP requests.")
    started = time.perf_counter()
    trace_ids = {quote(0, 500) for _ in range(2)}
    samples = fetch("/api/dashboard")["observations"]
    incidents = {event["incident_id"] for event in samples if event["trace_id"] in trace_ids}
    if len(incidents) != 1 or None in incidents:
        raise RuntimeError("The two HTTP 500 responses did not correlate to one incident.")
    incident_id = incidents.pop()
    path = f"/api/incidents/{incident_id}"
    incident = fetch(path)
    if not incident["root_cause"] or incident["state"] != "open":
        raise RuntimeError("Expected an open incident with a correlated root-cause hypothesis.")
    detection_ms = round((time.perf_counter() - started) * 1000, 1)
    print(f"Incident {incident_id}: {incident['anomaly_count']} anomalies; "
          f"both HTTP 500 responses correlated ({detection_ms} ms to API readback).")
    print(f"Hypothesis: {incident['root_cause']['summary']}")
    for _ in range(3):
        quote(2, 200)
    if fetch(path)["state"] != "recovered":
        raise RuntimeError("The incident did not recover after three healthy requests.")
    print("Recovery: 3 successful requests; incident marked recovered.")

    headers = {"X-Review-Key": review_key}
    fetch(f"{path}/proposal", method="POST", headers=headers)
    deadline = time.monotonic() + 50
    while time.monotonic() < deadline:
        proposal = fetch(path)["proposal"]
        validation = proposal["validation"]
        if validation["state"] == "passed":
            for name, passed in validation["checks"].items():
                print(f"  {'PASS' if passed else 'FAIL'} {name}")
            print(f"Isolated validation: {validation['elapsed_ms']} ms.")
            if approve:
                fetch(f"{path}/decision", method="POST", headers=headers, json={"action": "approve"})
                print("Approval recorded from the explicit --approve option.")
            else:
                print("Awaiting reviewer decision.")
            print(f"Dashboard: {dashboard_url.rstrip('/')}/#incidents")
            return
        if validation["state"] != "pending":
            raise RuntimeError(f"Validation {validation['state']}: {validation.get('detail', '')}")
        time.sleep(0.5)
    raise RuntimeError("Timed out waiting for isolated validation.")


def main():
    parser = argparse.ArgumentParser(description="Run the CodeMedic quote-service incident demo.")
    parser.add_argument("--clinic", default="http://127.0.0.1:8765")
    parser.add_argument("--service", default="http://127.0.0.1:8766")
    parser.add_argument("--dashboard-url", help="Dashboard URL shown after the demo.")
    parser.add_argument("--approve", action="store_true", help="Explicitly record reviewer approval.")
    args = parser.parse_args()
    with httpx.Client(timeout=8, trust_env=False) as client:
        try:
            run(client, args.clinic.rstrip("/"), args.service.rstrip("/"),
                os.getenv("CODEMEDIC_REVIEW_KEY", "local-demo-review"), args.approve,
                args.dashboard_url or args.clinic)
        except (httpx.HTTPError, RuntimeError) as error:
            parser.exit(1, f"Demo failed: {error}\n")


if __name__ == "__main__":
    main()
