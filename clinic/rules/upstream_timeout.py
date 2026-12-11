"""A dependency did not answer in time. Diagnosis only, for any service."""
from clinic.rules.base import Rule, Text

ERROR_CODE = "UPSTREAM_TIMEOUT"


def matches(observation: dict, signals: dict) -> bool:
    return "error" in signals and any(
        log["level"] == "error" and log["code"] == ERROR_CODE for log in observation["logs"])


RULE = Rule(
    id="upstream-timeout-v1",
    summary=Text(
        "Bağımlı bir servis zamanında yanıt vermedi. İstek, beklenen yanıt gelmeden başarısız oldu.",
        "A dependency did not respond in time. The request failed before the expected answer arrived."),
    basis=Text(
        "Anormal 5xx yanıtıyla aynı istekte UPSTREAM_TIMEOUT logu var.",
        "The same request that returned an anomalous 5xx logged UPSTREAM_TIMEOUT."),
    log_code=ERROR_CODE,
    matches=matches,
    priority=200,
)
