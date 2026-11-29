from math import sqrt
from statistics import mean, pstdev

MIN_SAMPLES = 12
WINDOW = 20
RECOVERY_SAMPLES = 3


def inspect(observation: dict, baseline: list[dict]) -> dict:
    if len(baseline) < MIN_SAMPLES:
        return {"ready": False, "sample_count": len(baseline), "signals": {}}

    durations = [sample["duration_ms"] for sample in baseline]
    latency_mean = mean(durations)
    latency_scale = max(pstdev(durations), 10)
    latency_delta = observation["duration_ms"] - latency_mean
    error_rate = mean(sample["status_code"] >= 500 for sample in baseline)
    error_scale = max(sqrt(error_rate * (1 - error_rate)), 0.05)
    error_delta = int(observation["status_code"] >= 500) - error_rate
    signals = {}
    if latency_delta >= 50 and latency_delta / latency_scale >= 3:
        signals["latency"] = {
            "observed": observation["duration_ms"],
            "expected": round(latency_mean, 2),
            "z": round(latency_delta / latency_scale, 2),
        }
    if error_delta >= 0.20 and error_delta / error_scale >= 3:
        signals["error"] = {
            "observed": 1, "expected": round(error_rate, 3),
            "z": round(error_delta / error_scale, 2),
        }
    return {"ready": True, "sample_count": len(baseline), "signals": signals}
