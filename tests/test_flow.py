import json
from dataclasses import replace
from concurrent.futures import ThreadPoolExecutor

import pytest
from fastapi.testclient import TestClient

from clinic import repair
from clinic.api import Settings, create_app
from clinic.store import Store
from clinic.validator import process_pending
from demo_service.api import app as demo

INGEST = {"X-Ingest-Key": "local-demo-ingest"}
REVIEW = {"X-Review-Key": "local-demo-review"}
REAL_REVIEW = {"X-Review-Key": "only-for-tests-distinct-review-key"}


@pytest.fixture
def settings(tmp_path):
    return Settings(tmp_path / "clinic.sqlite3", tmp_path / "queue")


@pytest.fixture
def api(settings):
    with TestClient(create_app(settings)) as client:
        yield client


def observation(index, status=200, *, service="quote-service", release="demo-1",
                duration=3, code=repair.ERROR_CODE):
    return {"service": service, "route": "/quote", "release": release, "trace_id": f"trace-{index}",
            "duration_ms": duration, "status_code": status,
            "logs": [{"level": "error", "code": code, "message": "Quote quantity was zero."}]
            if status >= 500 else []}


def ingest(api, event):
    response = api.post("/api/telemetry", headers=INGEST, json=event)
    assert response.status_code == 202, response.text
    return response.json()


def create_incident(api):
    for index in range(12):
        assert not ingest(api, observation(index))["ready"]
    receipt = ingest(api, observation(12, 500))
    assert receipt["ready"]
    return f"/api/incidents/{receipt['incident_id']}"


def test_telemetry_access_schema_and_dashboard(api):
    assert api.get("/").status_code == 200
    assert '<html lang="tr">' in api.get("/").text
    assert "frame-ancestors 'none'" in api.get("/").headers["Content-Security-Policy"]
    dashboard = api.get("/api/dashboard").json()
    assert dashboard["observations"] == []
    assert dashboard["demo_review_key"] is True
    assert api.post("/api/telemetry", json=observation(1)).status_code == 401
    bad = observation(1) | {"duration_ms": -1}
    assert api.post("/api/telemetry", headers=INGEST, json=bad).status_code == 422
    assert api.get("/api/incidents/does-not-exist").status_code == 404


def test_separates_releases_correlates_logs_and_recovers(api):
    path = create_incident(api)
    original = ingest(api, observation(12, 500))
    assert original["duplicate"] is True
    assert original["signals"]["error"]["z"] == 20
    changed = api.post("/api/telemetry", headers=INGEST, json=observation(12))
    assert changed.status_code == 409
    assert not ingest(api, observation(13, 500, release="demo-2"))["ready"]
    assert not ingest(api, observation(14, 500, service="other-service"))["ready"]
    assert ingest(api, observation(15, 500))["incident_id"] == original["incident_id"]
    details = api.get(path).json()
    assert details["root_cause"]["trace_id"] == "trace-12"
    assert details["anomaly_count"] == 2
    assert details["evidence"][0]["logs"][0]["code"] == repair.ERROR_CODE
    for index in range(16, 19):
        ingest(api, observation(index))
    assert api.get(path).json()["state"] == "recovered"
    assert api.get("/api/dashboard").json()["active_incidents"] == 0
    assert ingest(api, observation(19, 500))["incident_id"] != original["incident_id"]


def test_latency_only_incident_cannot_generate_repair(api):
    for index in range(12):
        ingest(api, observation(index))
    record = ingest(api, observation(12, duration=650))
    assert set(record["signals"]) == {"latency"}
    path = f"/api/incidents/{record['incident_id']}"
    assert api.get(path).json()["root_cause"] is None
    assert api.post(f"{path}/proposal", headers=REVIEW).status_code == 409


def test_review_requires_isolated_contract_result(api, settings):
    path = create_incident(api)
    assert api.post(f"{path}/proposal").status_code == 401
    assert api.post(f"{path}/decision", headers=REVIEW, json={"action": "approve"}).status_code == 409
    response = api.post(f"{path}/proposal", headers=REVIEW)
    assert response.status_code == 202
    assert response.json()["validation"]["state"] == "pending"
    assert api.post(f"{path}/proposal", headers=REVIEW).json()["job"] == response.json()["job"]
    assert api.post(f"{path}/decision", headers=REVIEW, json={"action": "approve"}).status_code == 409
    process_pending(settings.queue)
    proposal = api.get(path).json()["proposal"]
    assert proposal["validation"]["state"] == "passed"
    assert set(proposal["validation"]["checks"]) == set(repair.CHECKS)
    assert "raise ValueError" in proposal["diff"]
    decision = api.post(f"{path}/decision", headers=REVIEW, json={"action": "approve"})
    assert decision.status_code == 200
    assert decision.json()["decision"]["repository"] is None
    result_path = settings.queue / f"{proposal['job']['job_id']}.result.json"
    result_path.unlink()
    assert api.get(path).json()["proposal"]["validation"]["state"] == "passed"
    assert api.post(f"{path}/decision", headers=REVIEW, json={"action": "reject"}).status_code == 409
    assert api.post(f"{path}/publish", headers=REVIEW).status_code == 503


def test_stale_validation_is_not_reused(api, settings, monkeypatch):
    path = create_incident(api)
    response = api.post(f"{path}/proposal", headers=REVIEW).json()
    process_pending(settings.queue)
    api.post(f"{path}/decision", headers=REVIEW, json={"action": "approve"})
    monkeypatch.setattr(repair, "FINGERPRINT", "a" * 64)
    assert api.get(path).json()["proposal"]["validation"]["state"] == "obsolete"
    result = api.post(f"{path}/proposal", headers=REVIEW).json()
    assert result["job"] != response["job"]
    assert result["decision"] is None


def test_mismatched_result_cannot_approve(api, settings):
    path = create_incident(api)
    proposal = api.post(f"{path}/proposal", headers=REVIEW).json()
    job = proposal["job"]
    result_path = settings.queue / f"{job['job_id']}.result.json"
    result_path.write_text(json.dumps({
        **job, "fingerprint": "mismatched", "passed": True,
        "checks": dict.fromkeys(repair.CHECKS, True), "elapsed_ms": 0, "detail": "wrong job",
    }), encoding="utf-8")
    assert api.get(path).json()["proposal"]["validation"]["state"] == "pending"
    assert api.post(f"{path}/decision", headers=REVIEW, json={"action": "approve"}).status_code == 409


def test_publish_requires_matching_approval_and_is_idempotent(settings):
    class Publisher:
        calls = []

        def __init__(self, repository, token):
            assert repository == "example/medic"
            assert token == "test-token"

        def __enter__(self):
            return self

        def __exit__(self, *exc):
            pass

        def publish(self, incident_id, validation):
            assert validation["state"] == "passed"
            self.calls.append(incident_id)
            return {"number": 7, "url": "https://github.com/example/medic/pull/7", "branch": "demo"}

    configured = replace(settings, review_key=REAL_REVIEW["X-Review-Key"],
                         github_repository="example/medic", github_token="test-token")
    with TestClient(create_app(configured, publisher_factory=Publisher)) as api:
        assert api.get("/api/dashboard").json()["demo_review_key"] is False
        path = create_incident(api)
        assert api.post(f"{path}/proposal", headers=REAL_REVIEW).status_code == 202
        process_pending(settings.queue)
        assert api.post(f"{path}/publish", headers=REAL_REVIEW).status_code == 409
        decision = api.post(f"{path}/decision", headers=REAL_REVIEW, json={"action": "approve"})
        assert decision.json()["decision"]["repository"] == "example/medic"
        assert api.post(f"{path}/publish", headers=REAL_REVIEW).json()["number"] == 7
        assert api.post(f"{path}/publish", headers=REAL_REVIEW).json()["number"] == 7
        assert len(Publisher.calls) == 1


def test_concurrent_ingestion_keeps_one_incident(settings):
    store = Store(settings.db, settings.queue)
    store.setup()
    for index in range(12):
        store.ingest(observation(index))
    events = [observation(index, 500) for index in range(12, 22)]
    with ThreadPoolExecutor(max_workers=6) as pool:
        results = list(pool.map(store.ingest, events))
    assert len({result["incident_id"] for result in results}) == 1
    assert store.dashboard()["incidents"][0]["anomaly_count"] == 10


def test_demo_still_serves_the_fault_without_changing_source(monkeypatch):
    monkeypatch.delenv("CODEMEDIC_URL", raising=False)
    with TestClient(demo) as client:
        assert client.get("/quote", params={"quantity": 0}).json() == {"code": repair.ERROR_CODE}
        assert client.get("/quote", params={"quantity": 3}).json() == {"unit_price_cents": 433}
