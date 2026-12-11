import importlib.util
from pathlib import Path

PATH = Path(__file__).parents[2] / "migrations/versions/20261213_a5c7e9f1b3d6_writing_out_of_ten.py"
spec = importlib.util.spec_from_file_location("writing_out_of_ten", PATH)
migration = importlib.util.module_from_spec(spec)
spec.loader.exec_module(migration)

OLD_REPORT = {
    "max_total": 6,
    "total": 4.5,
    "band": "at",
    "scores": {"content": 1.5, "organisation": 1.2, "vocabulary": 0.9, "grammar": 0.9},
    "criteria": {
        "content": [{"code": "C1", "max": 0.3, "score": 0.3}, {"code": "C2", "max": 0.3, "score": 0.2}]
    },
    "summary": "kept",
}


def test_old_report_moves_to_ten_and_keeps_everything_else():
    r = migration._rescaled(OLD_REPORT, 10 / 6, 10.0)
    assert r["max_total"] == 10.0 and r["total"] == 7.5
    assert r["scores"]["content"] == 2.5
    assert r["criteria"]["content"][0] == {"code": "C1", "max": 0.5, "score": 0.5}
    assert r["criteria"]["content"][1]["score"] == 0.33
    assert r["band"] == "at" and r["summary"] == "kept"


def test_downgrade_brings_it_back():
    there = migration._rescaled(OLD_REPORT, 10 / 6, 10.0)
    back = migration._rescaled(there, 6 / 10, 6.0)
    assert (
        back["total"] == 4.5
        and back["scores"]["content"] == 1.5
        and back["criteria"]["content"][0]["max"] == 0.3
    )


def test_a_total_without_a_report_moves_too():
    # Before this migration every writing total was out of 6.
    assert migration._moved(4.5, None, 6.0, 10.0) == (7.5, None)


def test_a_report_already_on_the_target_scale_is_left_alone():
    there = migration._rescaled(OLD_REPORT, 10 / 6, 10.0)
    assert migration._moved(7.5, there, 6.0, 10.0) is None


def test_nothing_to_move_when_there_is_no_score():
    assert migration._moved(None, None, 6.0, 10.0) is None
