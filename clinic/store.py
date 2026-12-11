import json
import sqlite3
from contextlib import contextmanager
from datetime import UTC, datetime
from pathlib import Path
from uuid import uuid4

from clinic import detector, rules
from clinic.queue import read_json, write_json

RETRY_SECONDS = 45
EVIDENCE_LIMIT = 20


class Conflict(Exception):
    pass


class Missing(Exception):
    pass


def now() -> str:
    return datetime.now(UTC).isoformat(timespec="milliseconds")


class Store:
    def __init__(self, db: Path, queue: Path):
        self.db = db
        self.queue = queue

    def setup(self) -> None:
        self.db.parent.mkdir(parents=True, exist_ok=True)
        self.queue.mkdir(parents=True, exist_ok=True)
        with self.connect() as connection:
            connection.execute("PRAGMA journal_mode=WAL")
            connection.executescript("""
                CREATE TABLE IF NOT EXISTS observations (
                    sequence INTEGER PRIMARY KEY,
                    service TEXT NOT NULL, route TEXT NOT NULL, release TEXT NOT NULL,
                    trace_id TEXT NOT NULL, baseline INTEGER NOT NULL, payload TEXT NOT NULL,
                    UNIQUE(service, trace_id)
                );
                CREATE INDEX IF NOT EXISTS baseline_window
                    ON observations(service, route, release, baseline, sequence DESC);
                CREATE TABLE IF NOT EXISTS incidents (
                    id TEXT PRIMARY KEY, service TEXT NOT NULL, route TEXT NOT NULL,
                    release TEXT NOT NULL, state TEXT NOT NULL, updated_at TEXT NOT NULL,
                    payload TEXT NOT NULL
                );
                CREATE UNIQUE INDEX IF NOT EXISTS active_incident
                    ON incidents(service, route, release) WHERE state = 'open';
                CREATE TABLE IF NOT EXISTS proposals (
                    incident_id TEXT PRIMARY KEY REFERENCES incidents(id), payload TEXT NOT NULL
                );
            """)

    @contextmanager
    def connect(self, *, write: bool = False):
        connection = sqlite3.connect(self.db, timeout=5)
        try:
            connection.execute("PRAGMA foreign_keys=ON")
            if write:
                connection.execute("BEGIN IMMEDIATE")
            with connection:
                yield connection
        finally:
            connection.close()

    def ingest(self, observation: dict) -> dict:
        key = tuple(observation[field] for field in ("service", "route", "release"))
        with self.connect(write=True) as connection:
            row = connection.execute(
                "SELECT payload FROM observations WHERE service=? AND trace_id=?",
                (observation["service"], observation["trace_id"]),
            ).fetchone()
            if row:
                previous = json.loads(row[0])
                if any(previous[field] != value for field, value in observation.items()):
                    raise Conflict("This trace ID already has different telemetry.")
                return self.receipt(previous, duplicate=True)

            rows = connection.execute("""
                SELECT payload FROM observations WHERE service=? AND route=? AND release=?
                AND baseline=1 ORDER BY sequence DESC LIMIT ?
            """, (*key, detector.WINDOW)).fetchall()
            assessment = detector.inspect(observation, [json.loads(row[0]) for row in rows])
            event = {**observation, "received_at": now(), **assessment}
            event["incident_id"] = self.update_incident(connection, key, event)
            connection.execute("""
                INSERT INTO observations(service,route,release,trace_id,baseline,payload)
                VALUES (?,?,?,?,?,?)
            """, (*key, event["trace_id"], not event["signals"],
                  json.dumps(event)))
            return self.receipt(event, duplicate=False)

    @staticmethod
    def receipt(event: dict, *, duplicate: bool) -> dict:
        return {field: event[field] for field in ("incident_id", "signals", "sample_count", "ready")} | {
            "duplicate": duplicate,
        }

    def update_incident(self, connection, key: tuple, event: dict) -> str | None:
        row = connection.execute("""
            SELECT payload FROM incidents WHERE service=? AND route=? AND release=? AND state='open'
        """, key).fetchone()
        if not row and not event["signals"]:
            return None
        timestamp = event["received_at"]
        incident = json.loads(row[0]) if row else {
            "id": uuid4().hex, "service": key[0], "route": key[1], "release": key[2],
            "state": "open", "opened_at": timestamp, "recovered_at": None,
            "healthy_streak": 0, "anomaly_count": 0, "signal_types": [], "evidence": [],
            "root_cause": None,
        }
        if event["signals"]:
            incident["anomaly_count"] += 1
            incident["healthy_streak"] = 0
            incident["signal_types"] = sorted(set(incident["signal_types"]) | event["signals"].keys())
            evidence = {field: event[field] for field in (
                "received_at", "trace_id", "duration_ms", "status_code", "signals", "logs",
            )}
            incident["evidence"] = [*incident["evidence"], evidence][-EVIDENCE_LIMIT:]
            rule = rules.diagnose(event, event["signals"]) if incident["root_cause"] is None else None
            if rule:
                incident["root_cause"] = {
                    "rule": rule.id, "log_code": rule.log_code, "trace_id": event["trace_id"],
                    "summary": rule.summary.as_dict(), "basis": rule.basis.as_dict(),
                    "log_message": rule.log_message.as_dict() if rule.log_message else None,
                    "has_repair": rule.repair is not None,
                }
        else:
            if event["status_code"] >= 500:
                incident["healthy_streak"] = 0
            else:
                incident["healthy_streak"] += 1
                if incident["healthy_streak"] == detector.RECOVERY_SAMPLES:
                    incident.update(state="recovered", recovered_at=timestamp)
        incident["updated_at"] = timestamp
        connection.execute("""
            INSERT INTO incidents VALUES (?,?,?,?,?,?,?)
            ON CONFLICT(id) DO UPDATE SET
            state=excluded.state, updated_at=excluded.updated_at, payload=excluded.payload
        """, (incident["id"], *key, incident["state"], timestamp, json.dumps(incident)))
        return incident["id"]

    def dashboard(self) -> dict:
        with self.connect() as connection:
            connection.execute("BEGIN")
            recent = connection.execute(
                "SELECT payload FROM observations ORDER BY sequence DESC LIMIT 60",
            ).fetchall()
            incidents = connection.execute(
                "SELECT payload FROM incidents ORDER BY updated_at DESC, rowid DESC LIMIT 30",
            ).fetchall()
            routes = connection.execute("""
                SELECT service, route, release, COUNT(*) FROM observations
                GROUP BY service, route, release ORDER BY service, route, release
            """).fetchall()
            return {"observations": [json.loads(row[0]) for row in reversed(recent)],
                    "incidents": [{key: value for key, value in json.loads(row[0]).items() if key != "evidence"}
                                  for row in incidents],
                    "routes": [{"service": service, "route": route, "release": release, "count": count}
                               for service, route, release, count in routes],
                    "active_incidents": connection.execute(
                        "SELECT COUNT(*) FROM incidents WHERE state='open'",
                    ).fetchone()[0]}

    @staticmethod
    def incident(connection, incident_id: str) -> dict:
        row = connection.execute("SELECT payload FROM incidents WHERE id=?", (incident_id,)).fetchone()
        if not row:
            raise Missing("Incident not found.")
        return json.loads(row[0])

    def detail(self, incident_id: str) -> dict:
        with self.connect() as connection:
            connection.execute("BEGIN")
            incident = self.incident(connection, incident_id)
            proposal = self.proposal(connection, incident_id)
            return {**incident, "proposal": proposal}

    def proposal(self, connection, incident_id: str) -> dict | None:
        row = connection.execute("SELECT payload FROM proposals WHERE incident_id=?", (incident_id,)).fetchone()
        if not row:
            return None
        proposal = json.loads(row[0])
        job = proposal["job"]
        rule = rules.get(job["rule"])
        if rule is None or rule.repair is None or job["fingerprint"] != rule.fingerprint:
            return {**proposal, "validation": {"state": "obsolete"}}
        if proposal.get("reviewed_validation"):
            return {**proposal, "validation": proposal["reviewed_validation"]}
        try:
            result = read_json(self.queue / f"{job['job_id']}.result.json")
        except (OSError, ValueError):
            result = {}
        checks = result.get("checks")
        elapsed = result.get("elapsed_ms")
        has_result = (
            all(result.get(key) == value for key, value in job.items())
            and isinstance(checks, dict) and set(checks) == set(rule.repair.checks)
            and all(type(value) is bool for value in checks.values())
            and type(elapsed) is int and elapsed >= 0
            and isinstance(result.get("detail"), str)
        )
        if has_result:
            passed = all(checks.values()) and result.get("passed") is True
            validation = {"state": "passed" if passed else "failed", "checks": checks,
                          "detail": result["detail"], "elapsed_ms": elapsed}
        else:
            age = datetime.now(UTC) - datetime.fromisoformat(proposal["submitted_at"])
            validation = {"state": "expired" if age.total_seconds() >= RETRY_SECONDS else "pending"}
        return {**proposal, "validation": validation}

    @staticmethod
    def save_proposal(connection, proposal: dict) -> None:
        payload = {key: value for key, value in proposal.items() if key != "validation"}
        connection.execute("""
            INSERT INTO proposals VALUES (?,?)
            ON CONFLICT(incident_id) DO UPDATE SET payload=excluded.payload
        """, (proposal["incident_id"], json.dumps(payload)))

    def submit(self, incident_id: str) -> dict:
        with self.connect(write=True) as connection:
            incident = self.incident(connection, incident_id)
            rule = rules.get(incident["root_cause"]["rule"]) if incident["root_cause"] else None
            if rule is None or rule.repair is None:
                raise Conflict("No registered repair matches the observed evidence.")
            current = self.proposal(connection, incident_id)
            if current and current["validation"]["state"] not in ("expired", "failed", "obsolete"):
                return current
            job = {"job_id": uuid4().hex, "rule": rule.id, "fingerprint": rule.fingerprint}
            proposal = {"incident_id": incident_id, "job": job, "submitted_at": now(),
                        "decision": None, "publication": None,
                        "validation": {"state": "pending"}, "diff": rule.diff,
                        "target": rule.repair.target,
                        "check_labels": {name: label.as_dict() for name, label in rule.repair.checks.items()}}
            self.save_proposal(connection, proposal)
            write_json(self.queue / f"{job['job_id']}.job.json", job)
            return proposal

    def decide(self, incident_id: str, action: str, repository: str | None) -> dict:
        with self.connect(write=True) as connection:
            self.incident(connection, incident_id)
            proposal = self.proposal(connection, incident_id)
            if proposal is None or proposal["validation"]["state"] != "passed":
                raise Conflict("A passing validation is required before review.")
            if proposal["decision"]:
                existing = proposal["decision"]
                if existing["action"] != action:
                    raise Conflict("This proposal already has a recorded decision.")
                return proposal
            proposal["decision"] = {"action": action, "at": now(), "repository": repository}
            proposal["reviewed_validation"] = proposal["validation"]
            self.save_proposal(connection, proposal)
            return proposal

    def publication_candidate(self, incident_id: str, repository: str) -> dict:
        proposal = self.detail(incident_id)["proposal"]
        if not proposal or proposal["validation"]["state"] != "passed":
            raise Conflict("A passing validation is required before publication.")
        decision = proposal["decision"]
        if not decision or decision["action"] != "approve" or decision["repository"] != repository:
            raise Conflict("Approval for the configured repository must be recorded first.")
        return proposal

    def record_publication(self, incident_id: str, publication: dict) -> dict:
        with self.connect(write=True) as connection:
            proposal = self.proposal(connection, incident_id)
            if not proposal["publication"]:
                proposal["publication"] = publication
                self.save_proposal(connection, proposal)
            return proposal["publication"]
