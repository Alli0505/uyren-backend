"""Library copy: paged writes, only changed rows rewritten, guarded retirement, versions."""

import pytest
from sqlalchemy import select

from app.modules.library.models import LibraryItem
from app.modules.library.repository import grammar_topics_upto
from app.modules.library.sync import LibrarySyncRefused, sync_library, sync_source


def topic(tid, level, ord_, name="Topic"):
    return {
        "topic_id": tid,
        "level": level,
        "level_ord": ["A1", "A2", "B1", "B2", "C1"].index(level) + 1,
        "topic_ord": ord_,
        "topic_name_en": name,
        "topic_name_ru": f"{name} ru",
        "topic_name_kk": f"{name} kk",
    }


class FakeTilmate:
    def __init__(self, rows: dict[str, list[dict]], content_version="c1"):
        self.rows, self.version, self.requests = rows, content_version, []

    async def content_version(self):
        return self.version

    async def pages(self, path, order, page_size=1000):
        rows = self.rows.get(path, [])
        for start in range(0, len(rows), page_size):
            self.requests.append((path, start))
            yield rows[start : start + page_size]


async def items(app, source):
    async with app.state.sessionmaker() as session:
        rows = (await session.scalars(select(LibraryItem).where(LibraryItem.source == source))).all()
    return {r.id: r for r in rows}


async def _sync(app, client, name, **kw):
    async with app.state.sessionmaker() as session:
        return await sync_source(session, client, name, app.state.clock(), **kw)


async def test_copies_every_page_with_level_and_topic(app):
    words = [{"id": f"{i}-1", "level": "A1", "topic": "FD", "english": f"w{i}"} for i in range(2500)]
    client = FakeTilmate({"/vocab_words": words})

    result = await _sync(app, client, "vocab_words")

    stored = await items(app, "vocab_words")
    assert (result.seen, result.written, len(stored)) == (2500, 2500, 2500)
    assert len(client.requests) == 3  # 1000 rows a page
    assert (
        stored["7-1"].level == "A1"
        and stored["7-1"].topic == "FD"
        and stored["7-1"].payload["english"] == "w7"
    )


async def test_same_week_is_skipped_and_only_changed_rows_are_rewritten(app, clock):
    rows = [topic("G-A1-01", "A1", 1), topic("G-A1-02", "A1", 2)]
    client = FakeTilmate({"/grammar_topics": rows})
    await _sync(app, client, "grammar_topics")

    again = await _sync(app, client, "grammar_topics")
    assert not again.changed and again.version.startswith("week-")

    clock.advance(days=7)
    rows[1] = topic("G-A1-02", "A1", 2, name="Renamed")
    result = await _sync(app, client, "grammar_topics")
    assert (result.changed, result.seen, result.written) == (True, 2, 1)
    assert (await items(app, "grammar_topics"))["G-A1-02"].payload["topic_name_en"] == "Renamed"


async def test_listening_follows_the_content_version(app):
    client = FakeTilmate({"/listening_full": [{"id": "L-A1-01", "level": "A1"}]}, content_version="c1")
    assert (await _sync(app, client, "listening")).changed
    assert not (await _sync(app, client, "listening")).changed

    client.version = "c2"
    assert (await _sync(app, client, "listening")).changed


async def test_retiring_too_much_is_refused_unless_forced(app, clock):
    rows = [{"id": f"R-{i}", "level": "B1"} for i in range(10)]
    client = FakeTilmate({"/reading_full": rows})
    await _sync(app, client, "reading")

    client.version, client.rows["/reading_full"] = "c2", rows[:7]
    with pytest.raises(LibrarySyncRefused, match="retire 3 of 10"):
        await _sync(app, client, "reading")
    assert all(r.retired_at is None for r in (await items(app, "reading")).values())  # nothing kept

    forced = await _sync(app, client, "reading", force=True)
    assert forced.retired == 3
    back = (await items(app, "reading"))["R-9"]
    assert back.retired_at is not None

    client.version, client.rows["/reading_full"] = "c3", rows
    await _sync(app, client, "reading")
    assert (await items(app, "reading"))["R-9"].retired_at is None  # back again


async def test_empty_answer_changes_nothing_and_one_failing_source_spares_the_rest(app):
    client = FakeTilmate({"/vocab_words": [{"id": "1-1", "level": "A1", "topic": "FD"}]})

    with pytest.raises(LibrarySyncRefused, match="no rows"):
        await _sync(app, client, "grammar_topics")
    async with app.state.sessionmaker() as session:
        results = await sync_library(session, client, app.state.clock())

    assert [r.source for r in results] == ["vocab_words"]  # the empty sources are logged and skipped


async def test_rows_without_a_usable_id_are_skipped(app):
    client = FakeTilmate({"/vocab_words": [{"id": None}, {"id": "x" * 49}, {"id": "1-1", "level": "Z9"}]})

    await _sync(app, client, "vocab_words")

    stored = await items(app, "vocab_words")
    assert list(stored) == ["1-1"] and stored["1-1"].level is None


async def test_grammar_topics_up_to_a_level_in_tilmate_order(app):
    rows = [
        topic("G-B1-01", "B1", 1),
        topic("G-A1-02", "A1", 2),
        topic("G-A1-01", "A1", 1),
        topic("G-A2-01", "A2", 1),
    ]
    await _sync(app, FakeTilmate({"/grammar_topics": rows}), "grammar_topics")

    async with app.state.sessionmaker() as session:
        upto_a2 = await grammar_topics_upto(session, "A2")

    assert [t.id for t in upto_a2] == ["G-A1-01", "G-A1-02", "G-A2-01"]
    assert upto_a2[0].name_kk == "Topic kk"
