from app.modules.mission.coach import ScriptedDana, covered_points
from app.modules.mission.content import get_mission
from app.modules.speech.ports import ReplyContext, Transcript

CAFE = get_mission("a1-cafe")


def ctx(text, covered=frozenset(), en=1.0, rescue=False):
    heard = Transcript(text=text, languages={"en": en} if text else {})
    next_point = next((p.id for p in CAFE.points if p.id not in covered), None)
    return ReplyContext("a1-cafe", 1, heard, frozenset(covered), next_point, rescue)


async def reply_of(context):
    chunks = [c async for c in ScriptedDana(chunk_delay_s=0).stream_reply(context)]
    shown = "".join(c.text for c in chunks)
    spoken = "".join(c.text for c in chunks if c.speak)
    return shown, spoken


def test_points_are_found_in_natural_answers():
    assert covered_points(CAFE, "Hello! I'd like plov and green tea, please.") == {"greet", "order_self"}
    assert covered_points(CAFE, "For my friend pasta with cheese") == {"order_friend"}
    assert covered_points(CAFE, "Can I have the bill?") == {"bill"}
    assert covered_points(CAFE, "um") == set()


async def test_reply_acknowledges_and_asks_for_the_next_point():
    shown, spoken = await reply_of(ctx("Hello, I would like tea", covered={"greet", "order_self"}))

    assert "friend" in shown.lower()
    assert shown == spoken


async def test_nothing_heard_asks_again():
    shown, _ = await reply_of(ctx(""))

    assert "sorry" in shown.lower()


async def test_rescue_shows_a_kazakh_hint_but_speaks_only_english():
    shown, spoken = await reply_of(ctx("мен шай ішкім келеді", en=0.0, rescue=True))

    assert "Ағылшынша" in shown
    assert "Ағылшынша" not in spoken
    assert spoken.strip().startswith("Hello")


async def test_closing_line_after_the_last_point():
    covered = {p.id for p in CAFE.points}
    shown, _ = await reply_of(ctx("the bill please", covered=covered))

    assert "nice day" in shown.lower()


def test_unknown_mission_is_none():
    assert get_mission("nope") is None
