from app.modules.curriculum.builder import ItemRef, TaskRef, build_draft, place_comprehension
from app.modules.curriculum.themes import MIXED


def refs(level, theme, count, start=1):
    return [
        TaskRef(f"S-{level}-{theme[:2].upper()}-{i:02}", level, i, theme) for i in range(start, start + count)
    ]


def item(source, item_id, level="A1", stems=()):
    return ItemRef(source, item_id, level, frozenset(stems))


def kinds(unit):
    return [m.kind for m in unit.missions]


def _code(kind):
    return {"task": "t", "checkpoint": "cp", "listening": "L", "reading": "R"}[kind]


def placed(tasks, items, theme_stems=None):
    return place_comprehension(build_draft(tasks), items, theme_stems or {})


ITEMS = [item("listening", "L-A1-01"), item("reading", "R-A1-01")]


def test_each_unit_gets_one_clip_and_one_text():
    units = placed(
        refs("A1", "Food & drink", 6) + refs("A1", "Sport", 6),
        [
            item("listening", "L-A1-01"),
            item("listening", "L-A1-02"),
            item("reading", "R-A1-01"),
            item("reading", "R-A1-02"),
        ],
    )
    for unit in units:
        assert kinds(unit).count("listening") == 1 and kinds(unit).count("reading") == 1
    clips = [m.library_id for u in units for m in u.missions if m.kind == "listening"]
    assert sorted(clips) == ["L-A1-01", "L-A1-02"]


def test_positions_three_and_six_checkpoint_last():
    (unit,) = placed(refs("A1", "Food & drink", 7), ITEMS)
    assert [_code(k) for k in kinds(unit)] == ["t", "t", "L", "t", "t", "R", "t", "t", "cp"]
    assert unit.missions[2].library_id == "L-A1-01" and unit.missions[2].task_id is None


def test_short_unit_puts_reading_before_checkpoint():
    (unit,) = placed(refs("A1", "Food & drink", 5), ITEMS)
    assert [_code(k) for k in kinds(unit)] == ["t", "t", "L", "t", "t", "R", "cp"]


def test_two_task_unit_keeps_checkpoint_last():
    # Mixed units can be this small.
    (unit,) = placed(refs("A1", "Clothes", 2), ITEMS)
    assert unit.theme == MIXED
    assert [_code(k) for k in kinds(unit)] == ["t", "L", "R", "cp"]


def test_best_fit_and_no_reuse_within_a_level():
    stems = {
        ("A1", "Food & drink"): frozenset({"tea", "soup", "bread"}),
        ("A1", "Sport"): frozenset({"ball", "run"}),
    }
    units = placed(
        refs("A1", "Food & drink", 5) + refs("A1", "Sport", 5),
        [
            item("listening", "L-A1-01", stems={"ball", "run", "tea"}),
            item("listening", "L-A1-02", stems={"tea", "soup"}),
            item("reading", "R-A1-01", stems={"ball"}),
            item("reading", "R-A1-02", stems={"bread"}),
        ],
        stems,
    )
    by_theme = {u.theme: {m.kind: m.library_id for m in u.missions if m.library_id} for u in units}
    assert by_theme["Food & drink"] == {"listening": "L-A1-02", "reading": "R-A1-02"}
    assert by_theme["Sport"] == {"listening": "L-A1-01", "reading": "R-A1-01"}


def test_ties_and_zero_fit_take_smallest_id():
    (unit,) = placed(
        refs("A1", "Food & drink", 5),
        [item("listening", "L-A1-09"), item("listening", "L-A1-03"), item("reading", "R-A1-07")],
    )
    assert [m.library_id for m in unit.missions if m.library_id] == ["L-A1-03", "R-A1-07"]


def test_mixed_unit_scores_all_its_themes():
    stems = {("A1", "Clothes"): frozenset({"hat"}), ("A1", "Weather & seasons"): frozenset({"rain"})}
    (unit,) = placed(
        refs("A1", "Clothes", 2) + refs("A1", "Weather & seasons", 2),
        [
            item("listening", "L-A1-01"),
            item("listening", "L-A1-02", stems={"rain"}),
            item("reading", "R-A1-01"),
        ],
        stems,
    )
    assert unit.theme == MIXED
    assert next(m.library_id for m in unit.missions if m.kind == "listening") == "L-A1-02"


def test_levels_never_share_items():
    units = placed(refs("A1", "Food & drink", 5) + refs("A2", "Food & drink", 5), ITEMS)
    a2 = next(u for u in units if u.level == "A2")
    assert all(m.library_id is None for m in a2.missions)


def test_runs_out_quietly():
    units = placed(refs("A1", "Food & drink", 5) + refs("A1", "Sport", 5), ITEMS)
    assert kinds(units[0]).count("listening") == 1
    assert "listening" not in kinds(units[1]) and "reading" not in kinds(units[1])


def test_without_items_the_draft_is_unchanged():
    tasks = refs("A1", "Food & drink", 6)
    assert place_comprehension(build_draft(tasks), [], {}) == build_draft(tasks)
