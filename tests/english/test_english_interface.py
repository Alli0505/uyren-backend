"""English as the third interface language (`en`, `kk`, `ru`) and the default: every place where the server
picks or writes text by language."""

import asyncio
import re

import pytest

from app.modules.assessment.claude import RUBRIC, GradeResult, to_output
from app.modules.assessment.ports import GradeInput, TurnInput
from app.modules.assessment.report import Correction, Praise, Priority, Report
from app.modules.assessment.six_skills import SKILLS
from app.modules.assessment.stub import StubGrader, fallback_texts
from app.modules.curriculum.themes import can_do_en
from app.modules.library.repository import GrammarTopic
from app.modules.mission.script import script_from_task
from app.modules.placement.script import placement_script
from app.modules.practice.exercises import exercise_view, is_correct
from app.modules.practice.results import Answer
from app.modules.reminders.due import DAILY, STREAK, TEXTS, WARMUP, message_for
from app.modules.reminders.models import LANGS
from app.modules.writing.ports import WritingGradeInput
from app.modules.writing.prompt import system_prompt
from app.modules.writing.report import build_report
from app.modules.writing.stub import StubWritingGrader
from tests.assessment.helpers import signed_in
from tests.content.fixtures import task
from tests.practice.fixtures import GAP_CHOICE
from tests.writing.test_report import REF, TASK, TEXT, TOPICS, result

CYRILLIC = re.compile(r"[Ѐ-ӿ]")


def english(text: str) -> bool:
    return bool(text.strip()) and not CYRILLIC.search(text)


# Consent


async def test_the_consent_text_is_english_by_default(client):
    default = (await client.get("/v1/consent/current")).json()["data"]
    asked = (await client.get("/v1/consent/current?lang=en")).json()["data"]

    assert default == asked and default["lang"] == "en"
    assert english(default["title"]) and english(default["body_md"])
    assert all(english(p["purpose"]) for p in default["processors"])
    assert "parent or guardian" in default["body_md"]


async def test_the_consent_version_is_the_same_in_every_language(client):
    versions = {
        (await client.get(f"/v1/consent/current?lang={lang}")).json()["data"]["version"]
        for lang in ("en", "kk", "ru")
    }

    assert len(versions) == 1


# Reminders


def test_reminder_texts_exist_in_english():
    assert LANGS == ("en", "kk", "ru")
    for kind in (WARMUP, STREAK, DAILY):
        assert set(TEXTS[kind]) == set(LANGS)
        assert english(message_for(kind, 3, "en").body)
    assert "3" in message_for(STREAK, 3, "en").body


def test_an_unknown_stored_language_gets_the_english_reminder():
    assert message_for(DAILY, 0, "de").body == message_for(DAILY, 0, "en").body


@pytest.mark.parametrize("lang", ["en", "kk", "ru"])
async def test_a_device_registers_in_any_interface_language(client, lang):
    _, headers = await signed_in(client)

    response = await client.put(
        "/v1/devices", json={"token": "tok-1", "platform": "android", "lang": lang}, headers=headers
    )

    assert response.status_code == 204


async def test_a_device_without_a_language_is_english(app, client):
    from sqlalchemy import select

    from app.modules.reminders.models import PushDevice

    _, headers = await signed_in(client)

    response = await client.put(
        "/v1/devices", json={"token": "tok-1", "platform": "android"}, headers=headers
    )

    assert response.status_code == 204
    async with app.state.sessionmaker() as session:
        assert await session.scalar(select(PushDevice.lang)) == "en"


# Speaking report (assessment)


def _graded(text="Hello. I want plov and green tea."):
    script = script_from_task(task("S-X"))
    turns = [TurnInput(1, "p1", text, {"en": 1.0}, False, True, 4000)]
    return GradeInput(script=script, turns=turns, pronunciation=None)


def test_the_stub_grader_writes_english_notes_too():
    out = asyncio.run(StubGrader().grade(_graded()))

    for area in (a for a in out.areas if not a.not_scored):
        texts = out.texts[area.id]["en"]
        assert english(texts.praise) and english(texts.improve) and english(texts.praise_title)
    assert english(out.praise_en)


def test_the_fallback_texts_of_every_skill_have_english():
    for skill in SKILLS:
        for score in (10.0, 6.5, 3.0):
            texts = fallback_texts(skill, score)["en"]
            assert english(texts.praise) and english(texts.improve)


def test_the_grading_prompt_asks_for_simple_english_feedback():
    assert "A2" in RUBRIC and "simple English" in RUBRIC
    for field in ("conclusion_en", "why_en", "comment_en", "text_en"):
        assert field in RUBRIC or field.split("_")[0] in RUBRIC


def test_the_claude_grader_keeps_the_english_feedback():
    topics = [GrammarTopic("G-A2-26", "A2", "Verb + to-infinitive", "Глагол + to", "Етістік + to")]
    text = {"praise_title": "Good", "praise": " Good start. ", "improve_title": "Next", "improve": "More."}
    result_ = GradeResult.model_validate(
        {
            "points": [{"id": "p1", "covered": True}],
            "cover": 70,
            "grammar": 70,
            "vocabulary": 70,
            "texts": {skill: {"kk": text, "ru": text, "en": text} for skill in SKILLS},
            "corrections": [
                {
                    "original": "I want plov",
                    "better": "I'd like plov",
                    "why_kk": "к",
                    "why_ru": "р",
                    "why_en": "This is more polite.",
                    "kind": "grammar",
                    "topic_id": "G-A2-26",
                }
            ],
            "praise": [
                {"original": "green tea", "comment_kk": "к", "comment_ru": "р", "comment_en": "Nice."}
            ],
            "priorities": [
                {"text_kk": "к", "text_ru": "р", "text_en": "Use I'd like.", "topic_id": "G-A2-26"}
            ],
            "conclusion_kk": "к",
            "conclusion_ru": "р",
            "conclusion_en": "Well done!",
            "practise_words": [],
        }
    )
    data = GradeInput(
        script=_graded().script, turns=_graded().turns, pronunciation=None, grammar_topics=topics
    )

    out = to_output(result_, data, "claude")

    assert out.texts["cover"]["en"].praise == "Good start." and out.praise_en == "Well done!"
    assert out.corrections[0].why_en == "This is more polite."
    assert out.corrections[0].topic_name_en == "Verb + to-infinitive"
    assert out.praise[0].comment_en == "Nice."
    assert out.priorities[0].text_en == "Use I'd like." and out.priorities[0].topic_name_en


def test_reports_stored_before_english_read_with_empty_english_fields():
    old = {
        "status": "done",
        "grader": "stub-v1",
        "level": "A1",
        "praise_kk": "к",
        "praise_ru": "р",
        "areas": [{"id": "task", "score": 1.0, "note_kk": "к", "note_ru": "р"}],
    }

    report = Report.model_validate(old)

    assert report.praise_en == "" and report.areas[0].note_en == ""
    assert Correction(turn=1, original="a", better="b").why_en == ""
    assert Praise(turn=1, start=0, end=1, original="a").comment_en == ""
    assert Priority(text_kk="к", text_ru="р").text_en == ""


# Missions


def test_a_mission_carries_english_instructions_and_type_name():
    script = script_from_task(task("S-X"))
    bare = script_from_task(task("S-Y", instruction_en=None, type_name_en=None))

    assert english(script.instruction_en) and script.type_name_en == "At a place"
    assert script.answer_instruction_en.startswith("Read the card.")
    assert english(bare.answer_instruction_en) and bare.type_name_en == ""


def test_the_level_check_has_an_english_name():
    script = placement_script()

    assert script.type_name_en == "Level check" and english(script.instruction_en)


def test_can_do_in_english_names_the_theme():
    assert can_do_en("Food & drink") == "You can speak English about “Food & drink”"


# Practice


def test_an_exercise_has_an_english_variant_without_russian_or_kazakh_text():
    view = exercise_view("x", GAP_CHOICE)
    en, ru = view["en"], view["ru"]

    assert en["prompt"] == ru["prompt"] and en["accepted"] == ru["accepted"]
    assert [o["text"] for o in en["options"]] == [o["text"] for o in ru["options"]]
    assert [o["correct"] for o in en["options"]] == [o["correct"] for o in ru["options"]]
    assert en["instruction"] is None and en["explanation"] is None and en["rule"] is None
    assert all(o["explanation"] is None and o["rule"] is None for o in en["options"])
    assert ru["options"][1]["explanation"] is not None


def test_an_exercise_uses_english_text_when_the_data_has_it():
    payload = {**GAP_CHOICE, "instruction_en": "Choose one.", "explanation_en": "Because."}

    en = exercise_view("x", payload)["en"]

    assert en["instruction"] == "Choose one." and en["explanation"] == "Because."


def test_an_english_answer_is_marked_like_the_base_variant():
    payload = GAP_CHOICE
    right = next(o["text"] for o in exercise_view("x", payload)["ru"]["options"] if o["correct"])

    assert is_correct(payload, "en", right) and not is_correct(payload, "en", "nope")
    assert Answer(item_id="x", answer=right).lang == "en"


# Writing


def test_the_writing_prompt_asks_for_simple_english():
    prompt = system_prompt("en")

    assert "in simple English" in prompt and "A2" in prompt
    assert system_prompt("xx").endswith(prompt.rsplit("\n", 1)[-1])  # unknown language: English
    assert "in Kazakh" in system_prompt("kk") and "in Russian" in system_prompt("ru")


def test_the_stub_writing_grader_answers_in_english():
    data = WritingGradeInput(
        text="Hi Dias, I am late.", task=TASK.payload, level="A1", rubric_d=[], topics=[], lang="en"
    )

    out = asyncio.run(StubWritingGrader().grade(data))

    assert english(out.summary) and english(out.strengths[0]) and english(out.priorities[0]["text"])


def test_an_english_writing_report_has_no_russian_or_kazakh_text_of_ours():
    report = build_report(TEXT, TASK, REF, result(d_scores={}), "en", "stub-writing-v1", TOPICS)

    assert report["lang"] == "en"
    assert english(report["band_label"]) and "A1" in report["band_label"]
    subs = [s for rows in report["criteria"].values() for s in rows]
    # tilmate names the sub-criteria in Russian and Kazakh only: a Kazakh name beats a row with no label.
    assert subs and all(s["name"] for s in subs)
    assert all(english(w) for s in subs for w in s["why"])
    assert report["corrections"][0]["topic_name"] == "Verb + to"


async def test_a_writing_attempt_accepts_english_and_defaults_to_it():
    from app.modules.writing.api import AttemptBody

    body = {"attempt_id": "00000000-0000-0000-0000-000000000001", "text": "Hi"}

    assert AttemptBody.model_validate(body).lang == "en"
    assert AttemptBody.model_validate({**body, "lang": "en"}).lang == "en"
