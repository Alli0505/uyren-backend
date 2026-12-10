"""Free talk topics: random startable tasks of the learner's level, and its themes
(docs/onboarding-topics-v1.md)."""

import pytest
from sqlalchemy import update

from app.modules.content.models import TilmateTask
from app.modules.content.sync import sync_speaking
from app.modules.mission.catalog import load_script
from app.modules.topics.service import _topic
from tests.assessment.helpers import signed_in
from tests.content.fixtures import task
from tests.content.test_sync import StubClient
from tests.test_rate_limits import limit

FOOD, TOWN, SPORT = "Food & drink", "Town & places", "Sport"


def a1(n: int, **extra) -> dict:
    return task(f"S-A1-PL-{n:02d}", **extra)


async def seed(app, rows) -> None:
    async with app.state.sessionmaker() as session:
        await sync_speaking(session, StubClient("s1", rows), now=app.state.clock())


async def retire(app, task_id) -> None:
    async with app.state.sessionmaker() as session:
        await session.execute(
            update(TilmateTask).where(TilmateTask.id == task_id).values(retired_at=app.state.clock())
        )
        await session.commit()


async def random_topics(client, headers, **params):
    response = await client.get("/v1/topics/random", params=params, headers=headers)
    assert response.status_code == 200, response.text
    return response.json()["data"]


async def ids(client, headers, **params) -> list[str]:
    return [t["id"] for t in (await random_topics(client, headers, **params))["topics"]]


async def test_a_topic_carries_what_the_card_needs(app, client):
    await seed(app, [a1(1, title_en="At the café", theme=FOOD)])
    _, headers = await signed_in(client)

    data = await random_topics(client, headers)

    assert data == {
        "level": "A1",
        "topics": [
            {
                "id": "S-A1-PL-01",
                "level": "A1",
                "theme": FOOD,
                "theme_kk": "Тағам мен сусын",
                "theme_ru": "Еда и напитки",
                "theme_en": "Food & drink",
                "title_en": "At the café",
                "situation_en": "You are at a café with a friend. Your friend does not eat meat.",
                "type": "at_a_place",
                "type_name_kk": "Қалада: жағдаят",
                "type_name_ru": "В городе: ситуация",
                "type_name_en": "At a place",
                "points": 3,
                "speak_max_s": 60,
            }
        ],
    }


async def test_missing_optional_fields_do_not_break_a_topic(app, client):
    row = a1(1, theme="Brand new theme", points_en=["say hello", "  "], speak_max_s=None)
    del row["type_name_kk"], row["type_name_ru"]
    await seed(app, [row])
    _, headers = await signed_in(client)

    (topic,) = (await random_topics(client, headers))["topics"]

    assert topic["points"] == 1 and topic["speak_max_s"] is None
    assert topic["type_name_kk"] == "" and topic["type_name_ru"] == ""
    assert topic["theme_kk"] == "Brand new theme" and topic["theme_ru"] == "Brand new theme"


async def test_topics_come_from_the_learners_level(app, client):
    await seed(app, [a1(1), a1(2), task("S-B1-EX-01", level="B1"), task("S-B1-EX-02", level="B1")])
    _, headers = await signed_in(client)

    unset = await random_topics(client, headers)
    await client.put("/v1/level", json={"level": "B1"}, headers=headers)
    chosen = await random_topics(client, headers)

    assert unset["level"] == "A1" and {t["id"] for t in unset["topics"]} == {"S-A1-PL-01", "S-A1-PL-02"}
    assert chosen["level"] == "B1" and {t["id"] for t in chosen["topics"]} == {"S-B1-EX-01", "S-B1-EX-02"}


async def test_count_defaults_to_five_and_is_bounded(app, client):
    await seed(app, [a1(n) for n in range(1, 13)])
    _, headers = await signed_in(client)

    assert len(await ids(client, headers)) == 5
    assert len(await ids(client, headers, count=1)) == 1
    ten = await ids(client, headers, count=10)
    assert len(ten) == 10 and len(set(ten)) == 10
    for bad in ("0", "11", "-1", "many", "1.5"):
        response = await client.get("/v1/topics/random", params={"count": bad}, headers=headers)
        assert response.status_code == 422 and response.json()["error"]["code"] == "validation_error"


async def test_a_short_level_returns_what_it_has(app, client):
    await seed(app, [a1(1), a1(2)])
    _, headers = await signed_in(client)

    assert sorted(await ids(client, headers, count=10)) == ["S-A1-PL-01", "S-A1-PL-02"]


async def test_the_choice_is_shuffled(app, client):
    await seed(app, [a1(n) for n in range(1, 31)])
    _, headers = await signed_in(client)

    draws = {tuple(await ids(client, headers, count=10)) for _ in range(4)}

    assert len(draws) > 1


async def test_only_tasks_the_catalog_would_start_are_offered(app, client):
    rows = [a1(1, status="published"), a1(2, status="draft"), a1(3, status="published")]
    odd = task("placement", status="published")
    unstartable = task("A1-odd-id", status="published")
    await seed(app, [*rows, odd, unstartable])
    await retire(app, "S-A1-PL-03")
    _, headers = await signed_in(client)

    with_drafts = await ids(client, headers, count=10)
    limit(app, tilmate_published_only=True)
    published_only = await ids(client, headers, count=10)

    assert sorted(with_drafts) == ["S-A1-PL-01", "S-A1-PL-02"]
    assert published_only == ["S-A1-PL-01"]
    async with app.state.sessionmaker() as session:
        for task_id in with_drafts:
            assert await load_script(session, task_id, allow_draft_tasks=True) is not None
        for task_id in published_only:
            assert await load_script(session, task_id, allow_draft_tasks=False) is not None


async def test_a_theme_narrows_the_choice_and_an_unknown_one_is_empty(app, client):
    await seed(app, [a1(1, theme=FOOD), a1(2, theme=TOWN), a1(3, theme=TOWN)])
    _, headers = await signed_in(client)

    assert sorted(await ids(client, headers, theme=TOWN)) == ["S-A1-PL-02", "S-A1-PL-03"]
    assert await random_topics(client, headers, theme="Dragons") == {"level": "A1", "topics": []}
    assert await ids(client, headers, theme="town & places") == []  # exact match only


async def test_excluded_topics_are_skipped_while_enough_others_remain(app, client):
    await seed(app, [a1(n) for n in range(1, 9)])
    _, headers = await signed_in(client)
    seen = "S-A1-PL-01,S-A1-PL-02,S-A1-PL-03"

    for _ in range(5):
        drawn = await ids(client, headers, count=5, exclude=seen)
        assert len(drawn) == 5 and not set(drawn) & set(seen.split(","))


async def test_excluded_topics_fill_up_a_short_draw_without_duplicates(app, client):
    await seed(app, [a1(n) for n in range(1, 5)])
    _, headers = await signed_in(client)

    drawn = await ids(client, headers, count=3, exclude="S-A1-PL-01,S-A1-PL-02,S-A1-PL-01")
    everything = await ids(client, headers, count=10, exclude="S-A1-PL-01,S-A1-PL-02")

    assert len(drawn) == 3 and len(set(drawn)) == 3
    assert {"S-A1-PL-03", "S-A1-PL-04"} <= set(drawn)
    assert drawn[2] in ("S-A1-PL-01", "S-A1-PL-02")  # fresh ones first, the fill-up last
    assert sorted(everything) == [f"S-A1-PL-0{n}" for n in range(1, 5)]


async def test_exclude_ignores_ids_of_other_levels_and_unknown_tasks(app, client):
    await seed(app, [a1(1), a1(2)])
    _, headers = await signed_in(client)

    drawn = await ids(client, headers, exclude="S-B2-EX-01,S-A1-ZZ-999,S-A1-PL-01")

    assert drawn == ["S-A1-PL-02", "S-A1-PL-01"]


@pytest.mark.parametrize(
    "exclude",
    [
        "nope",
        "S-A1-PL-01;drop table",
        "S-A1-PL-01,placement",
        "S-D1-PL-01",
        "s-a1-pl-01",
        "S-A1-PL-01\n",
        " S-A1-PL-01",
        "S-A1-PL-01,",
        "S-A1-PL-01,,S-A1-PL-02",
        ",".join(f"S-A1-PL-{n:02d}" for n in range(1, 52)),
    ],
)
async def test_a_bad_exclude_list_is_a_validation_error(client, exclude):
    _, headers = await signed_in(client)

    response = await client.get("/v1/topics/random", params={"exclude": exclude}, headers=headers)

    assert response.status_code == 422, response.text
    error = response.json()["error"]
    assert error["code"] == "validation_error" and error["message"].startswith("exclude")


async def test_fifty_excluded_ids_are_accepted(app, client):
    await seed(app, [a1(1)])
    _, headers = await signed_in(client)

    exclude = ",".join(f"S-A1-PL-{n:02d}" for n in range(1, 51))

    assert await ids(client, headers, exclude=exclude) == ["S-A1-PL-01"]


async def test_a_theme_longer_than_any_real_one_is_refused(client):
    _, headers = await signed_in(client)

    response = await client.get("/v1/topics/random", params={"theme": "x" * 65}, headers=headers)

    assert response.status_code == 422


async def test_themes_list_the_levels_startable_tasks_in_everyday_order(app, client):
    rows = [
        a1(1, theme=SPORT),
        a1(2, theme=FOOD),
        a1(3, theme=FOOD),
        a1(4, theme="Zebra crossing"),
        a1(5, theme="Family & people"),
        a1(6, theme=TOWN, status="published"),
        task("S-B1-EX-01", level="B1", theme="Work & jobs"),
    ]
    await seed(app, rows)
    await retire(app, "S-A1-PL-05")
    _, headers = await signed_in(client)

    response = await client.get("/v1/topics/themes", headers=headers)

    assert response.status_code == 200
    assert response.json()["data"] == {
        "level": "A1",
        "themes": [
            {
                "theme": FOOD,
                "title_kk": "Тағам мен сусын",
                "title_ru": "Еда и напитки",
                "title_en": FOOD,
                "count": 2,
            },
            {
                "theme": TOWN,
                "title_kk": "Қала және орындар",
                "title_ru": "Город и места",
                "title_en": TOWN,
                "count": 1,
            },
            {"theme": SPORT, "title_kk": "Спорт", "title_ru": "Спорт", "title_en": SPORT, "count": 1},
            {
                "theme": "Zebra crossing",
                "title_kk": "Zebra crossing",
                "title_ru": "Zebra crossing",
                "title_en": "Zebra crossing",
                "count": 1,
            },
        ],
    }


async def test_themes_follow_the_level_and_the_published_only_switch(app, client):
    await seed(
        app, [a1(1, theme=FOOD), a1(2, theme=TOWN, status="published"), task("S-B2-EX-01", level="B2")]
    )
    _, headers = await signed_in(client)
    limit(app, tilmate_published_only=True)

    a1_themes = (await client.get("/v1/topics/themes", headers=headers)).json()["data"]
    await client.put("/v1/level", json={"level": "B2"}, headers=headers)
    b2_themes = (await client.get("/v1/topics/themes", headers=headers)).json()["data"]

    assert [t["theme"] for t in a1_themes["themes"]] == [TOWN]
    assert b2_themes == {"level": "B2", "themes": []}


async def test_every_offered_theme_can_be_drawn_from(app, client):
    await seed(app, [a1(1, theme=FOOD), a1(2, theme=TOWN)])
    _, headers = await signed_in(client)

    themes = (await client.get("/v1/topics/themes", headers=headers)).json()["data"]["themes"]

    for theme in themes:
        assert len(await ids(client, headers, theme=theme["theme"])) == theme["count"]


async def test_topics_need_a_signed_in_learner(client):
    assert (await client.get("/v1/topics/random")).status_code == 401
    assert (await client.get("/v1/topics/themes")).status_code == 401


async def test_shuffling_has_its_own_budget_apart_from_other_reads(app, client):
    _, headers = await signed_in(client)
    limit(app, reads_per_user_per_minute=1, topics_per_user_per_minute=2)

    statuses = [(await client.get("/v1/topics/random", headers=headers)).status_code for _ in range(3)]

    assert statuses == [200, 200, 429]
    assert (await client.get("/v1/me", headers=headers)).status_code == 200  # the read budget is untouched


def without_points(n: int) -> dict:
    row = a1(n, theme=SPORT)
    del row["points_en"]
    return row


UNSPEAKABLE = [
    a1(2, theme=SPORT, points_en=[]),
    a1(3, theme=SPORT, points_en=["  ", "\t", "", "\u00a0", "\u2003\u3000", "\x1f\n"]),
    without_points(4),
    a1(5, theme=SPORT, points_en=None),
    a1(6, theme=SPORT, points_en="say hello"),
    a1(7, theme=SPORT, points_en={"0": "say hello"}),
    a1(8, theme=SPORT, points_en=["say hello", 5]),
    a1(9, theme=SPORT, points_en=[["say hello"]]),
]


async def test_tasks_without_a_talking_point_are_not_offered(app, client):
    """The mission socket answers `mission_not_found` for a script with no points."""
    await seed(app, [a1(1, theme=FOOD), *UNSPEAKABLE])
    _, headers = await signed_in(client)

    drawn = await ids(client, headers, count=10)
    filled = await ids(client, headers, count=10, exclude="S-A1-PL-01")
    themes = (await client.get("/v1/topics/themes", headers=headers)).json()["data"]["themes"]

    assert drawn == ["S-A1-PL-01"] and filled == ["S-A1-PL-01"]
    assert await ids(client, headers, theme=SPORT) == []
    assert [(t["theme"], t["count"]) for t in themes] == [(FOOD, 1)]


async def test_every_offered_topic_builds_a_script_with_points(app, client):
    await seed(app, [a1(1), a1(2, points_en=["  ", "ask the price"]), *UNSPEAKABLE[1:]])
    _, headers = await signed_in(client)

    topics = (await random_topics(client, headers, count=10))["topics"]

    assert sorted(t["id"] for t in topics) == ["S-A1-PL-01", "S-A1-PL-02"]
    async with app.state.sessionmaker() as session:
        for topic in topics:
            script = await load_script(session, topic["id"], allow_draft_tasks=True)
            assert len(script.points) == topic["points"] >= 1


@pytest.mark.parametrize(
    ("points_en", "expected"),
    [(["a", " ", 5, None, ["b"], "c"], 2), ("say hello", 0), ({"a": "b"}, 0), (None, 0), (7, 0)],
)
def test_a_topic_counts_only_non_blank_strings_whatever_the_payload_holds(points_en, expected):
    row = TilmateTask(id="S-A1-PL-01", level="A1", theme=FOOD, title="T", type="at_a_place")
    row.payload = {"points_en": points_en, "situation_en": 5, "type_name_kk": ["x"], "speak_max_s": "60"}

    topic = _topic(row)

    assert topic["points"] == expected
    assert topic["situation_en"] == "" and topic["type_name_kk"] == "" and topic["speak_max_s"] is None


def test_a_topic_survives_a_payload_that_is_not_an_object():
    row = TilmateTask(id="S-A1-PL-01", level="A1", theme=FOOD, title="T", type="at_a_place")
    row.payload = ["not", "an", "object"]

    assert _topic(row)["points"] == 0


async def test_tasks_on_the_path_are_not_offered_as_free_topics(app, client):
    """Path tasks are done on the path, in their set (docs/daily-sets-v1.md); free talk keeps the rest."""
    from tests.curriculum.sets_helpers import ids, publish_sets, seed_content, set_missions

    await seed_content(app, {"A1": 1}, speaking=False)
    path_tasks = ids("A1", 1)["task"]
    await seed(app, [task(t, level="A1", type_ord=1) for t in path_tasks] + [a1(1), a1(2)])
    await publish_sets(app)
    _, headers = await signed_in(client)

    data = await random_topics(client, headers, level="A1", count=10)
    offered = {t["id"] for t in data["topics"]}
    on_path = {m.tilmate_task_id for m in (await set_missions(app))[0] if m.kind == "task"}

    assert len(on_path) == 3 and offered.isdisjoint(on_path)
    assert offered == {*path_tasks, "S-A1-PL-01", "S-A1-PL-02"} - on_path
