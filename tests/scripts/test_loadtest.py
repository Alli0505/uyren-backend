import pytest

from scripts.loadtest import (
    LearnerResult,
    OpenSockets,
    Thresholds,
    check,
    format_report,
    http_base,
    parse_args,
    path_missions,
    percentile,
    summarize,
)


def test_percentile_interpolates_between_ranks():
    values = [1.0, 2.0, 3.0, 4.0]

    assert percentile(values, 50) == pytest.approx(2.5)
    assert percentile(values, 0) == 1.0 and percentile(values, 100) == 4.0
    assert percentile([5.0, 1.0, 3.0], 50) == 3.0  # unsorted input
    assert percentile([], 95) is None


def test_percentile_refuses_an_out_of_range_rank():
    with pytest.raises(ValueError):
        percentile([1.0], 101)


def ok(*turns: float, start: float = 0.2) -> LearnerResult:
    return LearnerResult(completed=True, error=None, connect_s=0.01, start_s=start, turn_s=list(turns))


def failed(code: str) -> LearnerResult:
    return LearnerResult(completed=False, error=code, connect_s=None, start_s=None, turn_s=[])


def test_summary_counts_completions_errors_and_turns():
    results = [ok(0.5, 0.7), ok(0.6), failed("timeout"), failed("timeout"), failed("quota_exceeded")]

    summary = summarize(results, wall_s=10.0, peak_open=4)

    assert summary.users == 5 and summary.completed == 2
    assert summary.errors == {"timeout": 2, "quota_exceeded": 1}
    assert summary.error_rate == pytest.approx(0.6)
    assert summary.turns == 3
    assert summary.turn_p50_s == pytest.approx(0.6)
    assert summary.turn_max_s == pytest.approx(0.7)
    assert summary.turns_per_s == pytest.approx(0.3)
    assert summary.peak_open == 4


def test_a_clean_fast_run_passes():
    summary = summarize([ok(0.5, 0.6, 0.7) for _ in range(200)], wall_s=5)

    assert check(summary, Thresholds()) == []


def test_each_threshold_can_fail():
    slow = summarize([ok(3.0, 5.0, start=4.0)] * 199 + [failed("closed")], wall_s=5)

    failures = check(slow, Thresholds())

    assert len(failures) == 3  # p95 turn, p99 turn, p95 start; 0.5 % errors is under 1 %
    assert any("error rate" in f for f in check(slow, Thresholds(error_rate=0.005)))  # must be below


def test_a_run_without_any_turn_fails():
    summary = summarize([failed("connect_failed")], wall_s=1)

    assert any("no turn" in f for f in check(summary, Thresholds()))


def test_the_report_shows_the_measures_and_the_verdict():
    summary = summarize([ok(0.5), failed("timeout")], wall_s=2)

    passed = format_report(summary, [])
    failing = format_report(summary, ["p95 turn 3.00 s >= 2.50 s"])

    assert "users 2" in passed and "completed 1" in passed and "timeout: 1" in passed
    assert "p95" in passed and "PASS" in passed and "peak open sockets 0" in passed
    assert "FAIL" in failing and "p95 turn 3.00 s" in failing


def test_http_base_follows_the_socket_scheme():
    assert http_base("ws://127.0.0.1:8102") == "http://127.0.0.1:8102"
    assert http_base("wss://api.uyren.kz/") == "https://api.uyren.kz"
    with pytest.raises(ValueError):
        http_base("http://x")


def test_path_missions_lists_every_mission_in_order():
    path = {"units": [{"missions": [{"id": "a"}, {"id": "b"}]}, {"missions": [{"id": "c"}]}]}

    assert path_missions(path) == ["a", "b", "c"]
    assert path_missions({"units": []}) == []


def test_arguments_have_the_documented_defaults():
    args = parse_args([])

    assert args.users == 500 and args.ramp_s == 30 and args.url == "ws://127.0.0.1:8102"
    assert args.frames == 5 and args.frame_ms == 100 and args.level == "A1"
    assert parse_args(["--users", "10", "--mission", "S-A1-PL-01"]).mission == "S-A1-PL-01"


def test_open_sockets_keeps_the_peak():
    gauge = OpenSockets()
    with gauge, gauge:
        pass
    with gauge:
        pass

    assert gauge.now == 0 and gauge.peak == 2
