"""Grammar topics grouped into main parts, for the "practise a topic" screen (docs/practice-v1.md)."""

import json
from pathlib import Path

from app.modules.library.models import LibraryItem
from app.modules.practice.groups import GROUPS, OTHER, group_for
from app.modules.practice.models import TopicProgress
from tests.practice.helpers import learner_at, topic_row

# tilmate's 187 topics with their categories, as served on 8 Dec 2026 (GET /v1/grammar_topics).
REAL_TOPICS: dict[str, str] = json.loads(
    (Path(__file__).parent / "grammar_topic_categories.json").read_text(encoding="utf-8")
)


async def _seed(app, topic_id, level, category, ord_=1):
    payload = {**topic_row(topic_id, level, ord_), "category": category}
    async with app.state.sessionmaker() as session:
        await session.merge(
            LibraryItem(
                source="grammar_topics",
                id=topic_id,
                level=level,
                topic=None,
                payload=payload,
                payload_hash="h",
                synced_at=app.state.clock(),
            )
        )
        await session.commit()


def test_every_real_topic_falls_into_exactly_one_named_group():
    """Fails when tilmate adds a category the backend has no titles for: add it to GROUPS."""
    assert len(REAL_TOPICS) == 187
    named = {group.id for group in GROUPS}
    homes = {topic_id: group_for(category) for topic_id, category in REAL_TOPICS.items()}
    unmapped = sorted(topic_id for topic_id, group in homes.items() if group.id not in named - {OTHER.id})
    assert unmapped == []
    assert {group.id for group in homes.values()} == named - {OTHER.id}  # no main part is empty


def test_groups_have_titles_in_three_languages_and_a_fixed_order():
    assert 8 <= len(GROUPS) <= 13 and len({g.id for g in GROUPS}) == len(GROUPS)
    assert all(g.title_en and g.title_kk and g.title_ru for g in GROUPS)
    assert [g.id for g in GROUPS][:2] == ["verbs-tenses", "modal-verbs"] and GROUPS[-1] is OTHER
    tenses = group_for("Verbs & tenses")
    assert (tenses.title_en, tenses.title_ru) == ("Verbs & tenses", "Глаголы и времена")


def test_a_topic_without_a_category_or_with_a_new_one_still_has_a_group():
    assert group_for("") is OTHER and group_for(None) is OTHER
    new = group_for("Phrasal verbs & idioms")
    assert (new.id, new.title_en, new.title_kk, new.title_ru) == (
        "phrasal-verbs-idioms",
        "Phrasal verbs & idioms",
        "Phrasal verbs & idioms",
        "Phrasal verbs & idioms",
    )
    assert group_for("phrasal verbs &  idioms ").id == new.id


async def test_the_list_carries_groups_with_counts_and_each_topic_names_its_group(app, client):
    await _seed(app, "G-A2-01", "A2", "Verbs & tenses", 1)
    await _seed(app, "G-A2-02", "A2", "Pronouns", 2)
    await _seed(app, "G-A2-03", "A2", "Verbs & tenses", 3)
    await _seed(app, "G-A2-04", "A2", "", 4)
    await _seed(app, "G-A1-01", "A1", "Modal verbs", 1)
    await _seed(app, "G-A1-02", "A1", "Brand new part", 2)
    await _seed(app, "G-B1-01", "B1", "Reported speech", 1)  # above the learner: not listed
    user_id, headers = await learner_at(app, client, "A2")
    async with app.state.sessionmaker() as session:
        for topic_id in ("G-A2-03", "G-A1-01"):
            session.add(
                TopicProgress(
                    user_id=user_id,
                    topic_id=topic_id,
                    state="mastered",
                    recent=[],
                    updated_at=app.state.clock(),
                )
            )
        await session.commit()

    data = (await client.get("/v1/practice/grammar/topics", headers=headers)).json()["data"]

    assert data["groups"] == [
        {
            "id": "verbs-tenses",
            "title_en": "Verbs & tenses",
            "title_kk": "Етістіктер мен шақтар",
            "title_ru": "Глаголы и времена",
            "order": 1,
            "total": 2,
            "mastered": 1,
        },
        {
            "id": "modal-verbs",
            "title_en": "Modal verbs",
            "title_kk": "Модаль етістіктер",
            "title_ru": "Модальные глаголы",
            "order": 2,
            "total": 1,
            "mastered": 1,
        },
        {
            "id": "pronouns",
            "title_en": "Pronouns",
            "title_kk": "Есімдіктер",
            "title_ru": "Местоимения",
            "order": 3,
            "total": 1,
            "mastered": 0,
        },
        {
            "id": "brand-new-part",
            "title_en": "Brand new part",
            "title_kk": "Brand new part",
            "title_ru": "Brand new part",
            "order": 4,
            "total": 1,
            "mastered": 0,
        },
        {
            "id": "other",
            "title_en": "Other",
            "title_kk": "Басқа",
            "title_ru": "Другое",
            "order": 5,
            "total": 1,
            "mastered": 0,
        },
    ]
    groups = {t["id"]: t["group_id"] for t in data["topics"]}
    assert groups == {
        "G-A2-01": "verbs-tenses",
        "G-A2-02": "pronouns",
        "G-A2-03": "verbs-tenses",
        "G-A2-04": "other",
        "G-A1-01": "modal-verbs",
        "G-A1-02": "brand-new-part",
    }
    # The flat list is as before (an older app reads only it), with the English name added.
    first = data["topics"][0]
    assert set(first) == {"id", "level", "category", "name_kk", "name_ru", "name_en", "state", "group_id"}
    assert first["name_en"] == f"Topic {first['id']}"
    assert sum(g["total"] for g in data["groups"]) == len(data["topics"])
