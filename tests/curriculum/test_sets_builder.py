import random

from app.modules.curriculum.sets import SetItem, build_sets

ROUND = ["reading", "task", "writing"]
ORDER = ["listening", *ROUND * 3]


def clip(n, stems=(), title=None):
    return SetItem("listening", f"L-A1-{n:02d}", "A1", "story", frozenset(stems), title=title or f"Clip {n}")


def text(n, stems=(), genre="story"):
    return SetItem("reading", f"R-A1-{n:03d}", "A1", genre, frozenset(stems))


def task(n, type_ord=1, stems=(), theme=None):
    return SetItem(
        "task", f"A1-{n:03d}", "A1", str(type_ord), frozenset(stems), theme=theme, type_ord=type_ord
    )


def writing(n, kind_type="email", stems=()):
    return SetItem("writing", f"W-A1-{n:02d}", "A1", kind_type, frozenset(stems))


def content(n_clips=30, n_texts=101, n_tasks=110, n_writing=105):
    return (
        [clip(i) for i in range(1, n_clips + 1)]
        + [text(i) for i in range(1, n_texts + 1)]
        + [task(i, type_ord=(i - 1) % 10 + 1) for i in range(1, n_tasks + 1)]
        + [writing(i) for i in range(1, n_writing + 1)]
    )


def kinds(unit):
    return [m.kind for m in unit.missions]


def ids(unit):
    return [m.library_id or m.task_id or m.writing_id for m in unit.missions]


def test_thirty_clips_make_thirty_sets_of_ten_in_order():
    sets = build_sets("A1", content(), {})
    assert len(sets) == 30
    assert all(kinds(s) == ORDER for s in sets)
    assert [s.missions[0].library_id for s in sets] == [f"L-A1-{i:02d}" for i in range(1, 31)]
    assert [s.order for s in sets] == list(range(1, 31))
    used = [i for s in sets for i in ids(s)]
    assert len(used) == len(set(used)) == 300


def test_a_set_is_named_after_its_clip():
    sets = build_sets("A1", [clip(1, title="Welcome to Medeu"), text(1), task(1), writing(1)], {})
    assert sets[0].theme == sets[0].title_kk == sets[0].title_ru == "Welcome to Medeu"
    assert sets[0].can_do_kk == sets[0].can_do_ru == ""


def test_fewer_clips_make_fewer_sets():
    sets = build_sets("A1", content(n_clips=4), {})
    assert len(sets) == 4
    assert all(len(s.missions) == 10 for s in sets)


def test_a_kind_with_no_content_leaves_its_places_empty():
    sets = build_sets("A1", content(n_tasks=0), {})
    assert len(sets) == 30
    assert all(kinds(s) == ["listening", *["reading", "writing"] * 3] for s in sets)


def test_without_clips_there_are_no_sets():
    assert build_sets("A1", content(n_clips=0), {}) == []


def test_speaking_types_stay_proportional():
    sets = build_sets("A1", content(), {})
    types = [m.type_ord for s in sets for m in s.missions if m.kind == "task"]
    assert sorted({types.count(t) for t in range(1, 11)}) == [9]


def test_items_that_share_words_with_the_clip_land_in_its_set():
    vocab = {
        "Food & drink": frozenset({"apple", "cook", "soup"}),
        "Sport": frozenset({"ball", "goal", "team"}),
    }
    items = [
        clip(1, {"apple", "cook", "soup"}),
        clip(2, {"ball", "goal", "team"}),
        *[text(i, {"ball", "goal"} if i % 2 else {"apple", "soup"}) for i in range(1, 7)],
        *[task(i, stems={"team"} if i % 2 else {"cook"}) for i in range(1, 7)],
        *[writing(i, stems={"goal"} if i % 2 else {"soup"}) for i in range(1, 7)],
    ]
    food, sport = build_sets("A1", items, vocab)
    assert {m.library_id for m in food.missions if m.kind == "reading"} == {
        "R-A1-002",
        "R-A1-004",
        "R-A1-006",
    }
    assert {m.task_id for m in sport.missions if m.kind == "task"} == {"A1-001", "A1-003", "A1-005"}
    assert {m.writing_id for m in food.missions if m.kind == "writing"} == {"W-A1-02", "W-A1-04", "W-A1-06"}


def test_general_word_lists_do_not_decide_the_fit():
    vocab = {"Small words": frozenset({"the", "and"}), "Sport": frozenset({"ball"})}
    items = [
        clip(1, {"the", "and"}),
        clip(2, {"ball"}),
        text(1, {"the", "and"}),
        text(2, {"ball"}),
    ]
    _, sport = build_sets("A1", items, vocab)
    assert [m.library_id for m in sport.missions if m.kind == "reading"] == ["R-A1-002"]


def test_same_input_gives_the_same_plan():
    items = content()
    shuffled = list(items)
    random.Random(7).shuffle(shuffled)  # noqa: S311 - a fixed order for the test
    assert build_sets("A1", items, {}) == build_sets("A1", shuffled, {})


def test_only_the_level_asked_for_is_used():
    other = SetItem("reading", "R-A2-001", "A2", "story", frozenset())
    sets = build_sets("A1", [clip(1), other, text(1)], {})
    assert [m.library_id for m in sets[0].missions] == ["L-A1-01", "R-A1-001"]
