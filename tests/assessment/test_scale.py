"""Speaking reports are out of 10 (six skills × 10, averaged); older stored reports keep their own scale
(4 areas × 2.5 = 10, or 4 × 1.5 = 6) and are normalised."""

import pytest
from sqlalchemy import select

from app.modules.assessment.models import Assessment
from app.modules.assessment.report import (
    AREA_MAX,
    LEGACY_AREA_MAX,
    LEGACY_MAX_TOTAL,
    MAX_TOTAL,
    Area,
    area_share,
    band_for,
    normalised_area_score,
    normalised_total,
    stored_report,
    total_for,
)
from tests.review.helpers import ScriptedGrader, fresh_headers, graded_run
from tests.sign_in import tokens_for


def test_the_scale_is_six_skills_of_ten():
    assert (AREA_MAX, MAX_TOTAL) == (10.0, 10.0) and (LEGACY_AREA_MAX, LEGACY_MAX_TOTAL) == (1.5, 6.0)
    assert Area(id="cover", score=10.0).max == 10.0


def test_total_is_out_of_ten_and_a_skill_not_measured_is_left_out():
    scored = [Area(id=i, score=s) for i, s in (("cover", 10.0), ("fluency", 6.8), ("grammar", 8.0))]
    assert total_for([*scored, Area(id="pronunciation", score=7.2)]) == 8.0
    assert total_for([*scored, Area(id="pronunciation", score=None, not_scored=True)]) == 8.3


@pytest.mark.parametrize(
    ("total", "band"),
    [
        (10, "above"),
        (9.0, "above"),
        (8.9, "at"),
        (7.5, "at"),
        (7.4, "almost"),
        (6.0, "almost"),
        (5.9, "below"),
    ],
)
def test_bands_are_the_old_ones_times_ten_sixths(total, band):
    assert band_for(total) == band


@pytest.mark.parametrize(
    ("report", "expected"),
    [
        ({"total": 4.5, "max_total": 6.0}, 7.5),
        ({"total": 6.0, "max_total": 6.0}, 10.0),
        ({"total": 7.5, "max_total": 10.0}, 7.5),
        ({"total": 3.7}, 6.2),  # no max: an old report, out of 6
        ({"total": None, "max_total": 6.0}, None),
        ({"max_total": 10.0}, None),
        ({"total": True}, None),
        (None, None),
    ],
)
def test_a_total_is_normalised_by_its_own_maximum(report, expected):
    assert normalised_total(report) == expected


def test_an_area_score_is_normalised_by_its_own_maximum():
    assert normalised_area_score({"score": 0.9, "max": 1.5}) == 6.0
    assert normalised_area_score({"score": 0.9}) == 6.0  # no max: an old report
    assert normalised_area_score({"score": 1.9, "max": 2.5}) == 7.6
    assert normalised_area_score({"score": 7.6, "max": 10.0}) == 7.6
    assert normalised_area_score({"score": None, "max": 2.5}) is None
    assert area_share(Area(id="task", score=0.75, max=1.5)) == 0.5


def test_a_stored_report_without_maximums_is_read_as_an_old_one():
    report = stored_report(
        {"status": "done", "grader": "g", "level": "A1", "areas": [{"id": "task", "score": 1}]}
    )
    assert report.max_total == 6.0 and report.areas[0].max == 1.5
    kept = stored_report(
        {
            "status": "done",
            "grader": "g",
            "level": "A1",
            "max_total": 10.0,
            "areas": [{"id": "task", "score": 1, "max": 2.5}],
        }
    )
    assert kept.max_total == 10.0 and kept.areas[0].max == 2.5


async def _as_old_report(app, run_id, areas: dict[str, float]) -> None:
    """Rewrites a run's report as one graded before 8 Dec: four areas out of 1.5, total out of 6."""
    async with app.state.sessionmaker() as session:
        row = await session.scalar(select(Assessment).where(Assessment.run_id == run_id))
        old_areas = [{"id": k, "score": v, "max": 1.5} for k, v in areas.items()]
        old_areas.append({"id": "pronunciation", "score": None, "max": 1.5, "not_scored": True})
        total = round(sum(areas.values()) * 6.0 / (1.5 * len(areas)), 1)
        report = {k: v for k, v in row.report.items() if k not in ("version", "average", "nicely_done")}
        row.report = {**report, "areas": old_areas, "total": total, "max_total": 6.0}
        await session.commit()


async def _learner(client):
    data = await tokens_for(client, "learner-7015550190")
    return data["user"]["id"]


async def test_new_reports_say_ten_and_old_ones_keep_six(app, client):
    user_id = await _learner(client)
    old = await graded_run(
        app, user_id, grader=ScriptedGrader({"task": 1.0, "fluency": 1.0, "language": 1.0})
    )
    await _as_old_report(app, old, {"task": 0.9, "fluency": 0.9, "language": 0.9})
    new = await graded_run(
        app, user_id, grader=ScriptedGrader({"task": 2.0, "fluency": 2.0, "language": 2.0})
    )
    headers = fresh_headers(app, user_id)

    old_report = (await client.get(f"/v1/runs/{old}/report", headers=headers)).json()["data"]["report"]
    new_report = (await client.get(f"/v1/runs/{new}/report", headers=headers)).json()["data"]["report"]

    assert (old_report["total"], old_report["max_total"]) == (3.6, 6.0)  # stored as it was
    assert (new_report["total"], new_report["max_total"], new_report["band"]) == (8.0, 10.0, "at")
    assert all(a["max"] == 10.0 for a in new_report["areas"]) and len(new_report["areas"]) == 6
    # The earlier answer to the same task, on the 10 scale: 3.6 of 6 = 6.0 of 10.
    assert new_report["history"] == [6.0] and new_report["history_max_total"] == 10.0
    assert old_report["history"] == [] and old_report["history_max_total"] == 10.0


async def test_progress_mixes_old_and_new_reports_on_the_ten_scale(app, client):
    user_id = await _learner(client)
    old = await graded_run(app, user_id)
    await _as_old_report(app, old, {"task": 0.9, "fluency": 0.6, "language": 1.2})  # 3.6 of 6
    await graded_run(app, user_id, grader=ScriptedGrader({"task": 2.0, "fluency": 2.0, "language": 2.0}))
    headers = fresh_headers(app, user_id)

    data = (await client.get("/v1/progress?level=A1", headers=headers)).json()["data"]
    runs = (await client.get("/v1/runs", headers=headers)).json()["data"]["items"]

    assert [p["total"] for p in data["trend"]] == [6.0, 8.0]
    assert data["scale"] == {"max_total": 10.0, "area_max": 10.0}
    # Old areas by their own maximum (0.9, 0.6, 1.2 of 1.5); the new skills under the area older apps show.
    assert data["areas"] == {"task": 7.0, "fluency": 6.0, "language": 8.0, "pronunciation": None}
    assert data["skill_areas"] == {
        "pronunciation": None,
        "intonation": None,
        "cover": 8.0,
        "fluency": 8.0,
        "grammar": 8.0,
        "vocabulary": 8.0,
    }
    assert data["skills"]["speaking"] == {"done": 1, "recent_total": 7.0, "max_total": 10.0}
    assert data["skills"]["writing"]["max_total"] == 10.0
    # A run in the history keeps its own total and says what it is out of.
    assert [(r["total"], r["max_total"]) for r in runs] == [(8.0, 10.0), (3.6, 6.0)]


def test_the_grading_prompt_asks_for_three_skills_from_0_to_100():
    from app.modules.assessment.claude import RUBRIC

    assert "You score three skills from 0 to 100" in RUBRIC and "2.5" not in RUBRIC
