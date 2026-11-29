from clinic.detector import inspect


def baseline(count=12, failures=0):
    return [{"duration_ms": 3, "status_code": 500 if index < failures else 200}
            for index in range(count)]


def test_requires_prior_observations():
    result = inspect({"duration_ms": 900, "status_code": 500}, baseline(count=11))
    assert result == {"ready": False, "sample_count": 11, "signals": {}}


def test_detects_both_signals_at_zero_variance():
    result = inspect({"duration_ms": 82, "status_code": 500}, baseline())
    assert result["signals"] == {
        "latency": {"observed": 82, "expected": 3, "z": 7.9},
        "error": {"observed": 1, "expected": 0, "z": 20},
    }


def test_small_latency_jump_and_expected_errors_are_ignored():
    result = inspect({"duration_ms": 36, "status_code": 500}, baseline(count=20, failures=4))
    assert result["signals"] == {}


def test_low_occurrence_error_is_detected_against_nonzero_rate():
    result = inspect({"duration_ms": 3, "status_code": 500}, baseline(count=20, failures=1))
    assert result["signals"]["error"]["expected"] == 0.05
    assert result["signals"]["error"]["z"] == 4.36
