import json
from datetime import UTC, datetime

from app.modules.content.writing_models import WritingReference, WritingTask
from app.modules.content.writing_sync import FIXTURE
from app.modules.library.repository import GrammarTopic
from app.modules.writing.report import build_report
from app.modules.writing.scoring import GraderResult

DATA = json.loads(FIXTURE.read_text(encoding="utf-8"))
NOW = datetime(2026, 12, 2, tzinfo=UTC)
TASK = WritingTask(id="W-A1-01", level="A1", payload=next(t for t in DATA["tasks"] if t["id"] == "W-A1-01"))
REF = WritingReference(id="writing", criteria=DATA["criteria"], rubric=DATA["rubric"], bands=DATA["bands"])
D_CODES = [r["code"] for r in DATA["rubric"] if r["kind"] == "D"]
TOPICS = {"G-A2-26": GrammarTopic("G-A2-26", "A2", "Verb + to", "Глагол + to-инфинитив", "Етістік + to")}
TEXT = "Hi Dias 😀! I want invite you. I am late. Sorry, I am late.\nAsel"


def result(**over) -> GraderResult:
    fields = {
        "off_topic": False,
        "unsafe": False,
        "points_covered": [True, True, False],
        "d_scores": {code: (0.2, f"why {code}") for code in D_CODES},
        "sentences": [{"G2": "minor"}, {}, {}],
        "corrections": [
            {
                "original": "want invite",
                "suggestion": "want to invite",
                "type": "grammar",
                "sub": "G2",
                "severity": "minor",
                "explanation": "После want нужен to.",
                "topic_id": "G-A2-26",
            }
        ],
        "praise": [{"original": "Sorry, I am late.", "comment": "Вежливо."}],
        "summary": "Понятно.",
        "strengths": ["Тон дружеский."],
        "priorities": [{"text": "want to", "topic_id": "G-A2-26"}],
        "improved_text": "Hi Dias! I want to invite you.",
    }
    return GraderResult(**{**fields, **over})


def report(**over):
    return build_report(TEXT, TASK, REF, result(**over), "ru", "stub-writing-v1", TOPICS)


def _slice(text: str, start: int, end: int) -> str:
    return text.encode("utf-16-le")[start * 2 : end * 2].decode("utf-16-le")


def test_report_has_tilmates_shape():
    r = report()
    assert r["status"] == "graded" and r["task_id"] == "W-A1-01" and r["level"] == "A1" and r["lang"] == "ru"
    assert r["max_total"] == 10 and r["provisional"] is True and r["grader"] == "stub-writing-v1"
    assert set(r["criteria"]) == {"content", "organisation", "vocabulary", "grammar"}
    assert all(len(subs) == 5 for subs in r["criteria"].values())
    c1 = r["criteria"]["content"][0]
    assert (c1["code"], c1["kind"], c1["max"], c1["score"]) == ("C1", "M", 0.5, 0.33)
    assert c1["why"] == ["Раскрыто пунктов задания: 2 из 3."]
    assert r["word_count"] == 14 and r["sentence_count"] == 5


def test_report_totals_are_sums_of_rounded_subscores():
    r = report()
    for criterion, subs in r["criteria"].items():
        assert r["scores"][criterion] == round(sum(s["score"] for s in subs), 2)
    assert r["total"] == round(sum(r["scores"].values()), 2)


def test_spans_are_utf16_after_emoji():
    r = report()
    c = r["corrections"][0]
    assert _slice(TEXT, c["start"], c["end"]) == c["original"] == "want invite"
    assert c["criterion"] == "grammar" and c["topic_name"] == "Глагол + to-инфинитив"
    p = r["praise"][0]
    assert _slice(TEXT, p["start"], p["end"]) == p["original"] == "Sorry, I am late"


def test_correction_indices_sit_under_their_subcriterion():
    r = report()
    g2 = next(s for s in r["criteria"]["grammar"] if s["code"] == "G2")
    assert g2["corrections"] == [0]


def test_unlocated_quote_is_dropped_and_praise_never_overlaps_a_correction():
    r = report(
        corrections=[{**result().corrections[0]}, {**result().corrections[0], "original": "not in the text"}],
        praise=[{"original": "I want invite you", "comment": "x"}, {"original": "I am late", "comment": "y"}],
    )
    assert [c["original"] for c in r["corrections"]] == ["want invite"]
    assert [p["original"] for p in r["praise"]] == ["I am late"]


def test_unknown_topic_becomes_null_and_corrections_capped_at_12():
    many = [
        {**result().corrections[0], "original": "I", "topic_id": "G-XX-99", "sub": "V2", "type": "vocabulary"}
    ] * 20
    r = report(corrections=many)
    assert len(r["corrections"]) <= 12
    assert all(c["topic_id"] is None and c["topic_name"] is None for c in r["corrections"])


def test_band_label_uses_task_level():
    r = report(d_scores={code: (0.1, "") for code in D_CODES})
    assert r["band"] in {"almost", "below"}
    assert "A1" in r["band_label"] and "{L}" not in r["band_label"]


def test_kazakh_report_uses_kazakh_names():
    r = build_report(TEXT, TASK, REF, result(), "kk", "stub-writing-v1", TOPICS)
    assert r["criteria"]["content"][0]["name"] == "Тапсырма пункттері ашылған"
    assert r["corrections"][0]["topic_name"] == "Етістік + to"


def test_each_criterion_is_out_of_two_and_a_half():
    """tilmate judges on its 0.3 grid; the report shows every text out of 10, 2.5 per criterion."""
    r = report(d_scores={code: (0.3, "") for code in D_CODES})
    assert all(s["max"] == 0.5 for subs in r["criteria"].values() for s in subs)
    assert all(score <= 2.5 for score in r["scores"].values())
    full = report(
        d_scores={code: (0.3, "") for code in D_CODES},
        points_covered=[True, True, True],
        sentences=[],
        corrections=[],
    )
    assert full["scores"]["grammar"] == 2.5


def test_band_follows_tilmates_floors_on_the_ten_point_scale():
    r = report(
        d_scores={code: (0.3, "") for code in D_CODES},
        points_covered=[True] * 3,
        sentences=[],
        corrections=[],
    )
    assert r["band"] in {"above", "at"} and r["total"] >= 7.5
