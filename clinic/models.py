from typing import Annotated, Literal

from pydantic import BaseModel, ConfigDict, Field, StringConstraints

Label = Annotated[str, StringConstraints(pattern=r"^[a-zA-Z0-9._-]+$", max_length=64)]


class LogEvent(BaseModel):
    model_config = ConfigDict(extra="forbid")

    level: Literal["info", "warning", "error"]
    code: Label
    message: str = Field(min_length=1, max_length=300)


class Observation(BaseModel):
    model_config = ConfigDict(extra="forbid")

    service: Label
    route: str = Field(pattern=r"^/[a-zA-Z0-9_/.{}-]*$", max_length=120)
    release: Label
    trace_id: Label
    duration_ms: float = Field(ge=0, le=300_000, allow_inf_nan=False)
    status_code: int = Field(ge=100, le=599)
    logs: list[LogEvent] = Field(default_factory=list, max_length=8)
