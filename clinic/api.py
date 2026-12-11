import os
from contextlib import asynccontextmanager
from dataclasses import dataclass
from hmac import compare_digest
from pathlib import Path
from typing import Literal

from fastapi import Depends, FastAPI, Header, HTTPException, Request
from fastapi.responses import FileResponse, JSONResponse
from fastapi.staticfiles import StaticFiles
from pydantic import BaseModel, ConfigDict

from clinic.models import Observation
from clinic import rules
from clinic.publisher import REPO_PATTERN, GitHubPublisher, PublishError
from clinic.store import Conflict, Missing, Store

DEMO_REVIEW_KEY = "local-demo-review"
DEMO_INGEST_KEY = "local-demo-ingest"
STATIC = Path(__file__).with_name("static")


@dataclass(frozen=True)
class Settings:
    db: Path
    queue: Path
    ingest_key: str = DEMO_INGEST_KEY
    review_key: str = DEMO_REVIEW_KEY
    github_repository: str = ""
    github_token: str = ""

    @property
    def publish_target(self) -> str | None:
        if (len(self.review_key) >= 24 and self.review_key != self.ingest_key
                and self.github_token and REPO_PATTERN.fullmatch(self.github_repository)
                and self.github_repository.split("/")[1] not in (".", "..")):
            return self.github_repository
        return None

    @classmethod
    def from_env(cls):
        return cls(
            Path(os.getenv("CODEMEDIC_DB", "data/clinic.sqlite3")),
            Path(os.getenv("CODEMEDIC_QUEUE", "data/queue")),
            os.getenv("CODEMEDIC_INGEST_KEY", DEMO_INGEST_KEY),
            os.getenv("CODEMEDIC_REVIEW_KEY", DEMO_REVIEW_KEY),
            os.getenv("CODEMEDIC_GITHUB_REPO", ""),
            os.getenv("CODEMEDIC_GITHUB_TOKEN", ""),
        )


class Decision(BaseModel):
    model_config = ConfigDict(extra="forbid")
    action: Literal["approve", "reject"]


def authorize(expected: str, supplied: str) -> None:
    if not expected or not compare_digest(expected.encode(), supplied.encode()):
        raise HTTPException(401, "Invalid or missing access key.")


def create_app(settings: Settings | None = None, *, publisher_factory=GitHubPublisher) -> FastAPI:
    settings = settings or Settings.from_env()
    store = Store(settings.db, settings.queue)

    @asynccontextmanager
    async def lifespan(_app):
        store.setup()
        yield

    api = FastAPI(title="CodeMedic AI", version="0.1.0", lifespan=lifespan)
    api.mount("/static", StaticFiles(directory=STATIC), name="static")

    @api.exception_handler(Missing)
    async def missing(_request: Request, error: Missing):
        return JSONResponse({"detail": str(error)}, 404)

    @api.exception_handler(Conflict)
    async def conflict(_request: Request, error: Conflict):
        return JSONResponse({"detail": str(error)}, 409)

    @api.exception_handler(PublishError)
    async def publication_error(_request: Request, error: PublishError):
        return JSONResponse({"detail": str(error)}, 502)

    def ingest_access(x_ingest_key: str = Header(default="")):
        authorize(settings.ingest_key, x_ingest_key)

    def reviewer_access(x_review_key: str = Header(default="")):
        authorize(settings.review_key, x_review_key)

    review = [Depends(reviewer_access)]

    @api.get("/", include_in_schema=False)
    def home():
        return FileResponse(STATIC / "index.html", headers={"Content-Security-Policy":
            "default-src 'self'; object-src 'none'; base-uri 'none'; frame-ancestors 'none'"})

    @api.get("/health")
    def health():
        return {"ok": True}

    @api.post("/api/telemetry", status_code=202, dependencies=[Depends(ingest_access)])
    def telemetry(observation: Observation):
        return store.ingest(observation.model_dump())

    @api.get("/api/dashboard")
    def dashboard():
        return {**store.dashboard(), "publish_target": settings.publish_target,
                "demo_review_key": settings.review_key == DEMO_REVIEW_KEY}

    @api.get("/api/incidents/{incident_id}")
    def incident(incident_id: str):
        return store.detail(incident_id)

    @api.post("/api/incidents/{incident_id}/proposal", status_code=202, dependencies=review)
    def propose(incident_id: str):
        return store.submit(incident_id)

    @api.post("/api/incidents/{incident_id}/decision", dependencies=review)
    def decide(incident_id: str, decision: Decision):
        return store.decide(incident_id, decision.action, settings.publish_target)

    @api.post("/api/incidents/{incident_id}/publish", dependencies=review)
    def publish(incident_id: str):
        if not settings.publish_target:
            raise HTTPException(503, "GitHub publication is disabled in this instance.")
        proposal = store.publication_candidate(incident_id, settings.publish_target)
        if proposal["publication"]:
            return proposal["publication"]
        rule = rules.get(proposal["job"]["rule"])
        if rule is None or rule.repair is None:
            raise Conflict("No registered repair matches the observed evidence.")
        with publisher_factory(settings.publish_target, settings.github_token) as publisher:
            publication = publisher.publish(incident_id, proposal["validation"], rule)
        return store.record_publication(incident_id, publication)

    return api


app = create_app()
