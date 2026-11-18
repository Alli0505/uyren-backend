from app.modules.mission.coach import ScriptedDana
from app.modules.mission.ports import ReplyContext
from app.modules.mission.script import script_from_task
from app.modules.speech.ports import Transcript
from tests.content.fixtures import task

SCRIPT = script_from_task(task("S-A1-PL-01", title_en="At the café"))


def ctx(text, covered=(), just_covered=None, rescue=False, en=1.0):
    heard = Transcript(text, {"en": en} if text else {})
    return ReplyContext(SCRIPT, 1, heard, frozenset(covered), just_covered, rescue)


async def reply_of(context):
    chunks = [c async for c in ScriptedDana(chunk_delay_s=0).stream_reply(context)]
    return "".join(c.text for c in chunks).strip(), "".join(c.text for c in chunks if c.speak).strip()


async def test_covered_point_is_acknowledged_and_the_next_one_asked():
    shown, spoken = await reply_of(ctx("Hello, nice to meet you", covered={"p1"}, just_covered="p1"))

    assert shown.endswith("Please order a main dish and a drink for you.")
    assert shown == spoken


async def test_short_answer_asks_for_a_little_more_on_the_same_point():
    shown, _ = await reply_of(ctx("Hello there"))

    assert "more" in shown.lower() and shown.endswith("Please say hello.")


async def test_nothing_heard_asks_again():
    shown, _ = await reply_of(ctx(""))

    assert shown.startswith("Sorry") and shown.endswith("Please say hello.")


async def test_rescue_shows_a_kazakh_hint_and_speaks_only_english():
    shown, spoken = await reply_of(ctx("мен шай ішкім келеді", rescue=True, en=0.0))

    assert "Ағылшынша" in shown
    assert "Ағылшынша" not in spoken and spoken == "Please say hello."


async def test_closing_after_the_last_point():
    shown, _ = await reply_of(
        ctx("Can I have the bill please", covered={"p1", "p2", "p3"}, just_covered="p3")
    )

    assert shown.endswith(SCRIPT.closing)
