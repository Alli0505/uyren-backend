from app.modules.curriculum.builder import MAX_MIXED_UNIT, TaskRef, build_draft
from app.modules.curriculum.themes import MIXED


def refs(level, theme, count, start=1, type_ord_of=lambda i: i):
    return [
        TaskRef(f"S-{level}-{theme[:2].upper()}-{i:02d}", level, type_ord_of(i), theme)
        for i in range(start, start + count)
    ]


def test_themes_with_five_or_more_tasks_become_units_in_everyday_order():
    tasks = refs("A1", "Sport", 6) + refs("A1", "Food & drink", 5) + refs("A1", "Family & people", 7)

    units = build_draft(tasks)

    assert [u.theme for u in units] == ["Family & people", "Food & drink", "Sport"]
    assert [u.order for u in units] == [1, 2, 3]
    assert units[1].title_kk == "Тағам мен сусын" and units[1].title_ru == "Еда и напитки"


def test_missions_follow_type_order_and_the_last_is_the_checkpoint():
    tasks = refs("A1", "Food & drink", 5, type_ord_of=lambda i: 10 - i)

    unit = build_draft(tasks)[0]

    assert [m.type_ord for m in unit.missions] == sorted(m.type_ord for m in unit.missions)
    assert [m.kind for m in unit.missions] == ["task"] * 4 + ["checkpoint"]


def test_small_themes_merge_into_mixed_units_of_at_most_eight():
    tasks = (
        refs("B2", "Clothes", 4)
        + refs("B2", "Sport", 4)
        + refs("B2", "Work & jobs", 3)
        + refs("B2", "Food & drink", 5)
    )

    units = build_draft(tasks)

    assert units[0].theme == "Food & drink"
    mixed = [u for u in units if u.theme == MIXED]
    assert [len(u.missions) for u in mixed] == [MAX_MIXED_UNIT, 3]
    assert mixed[0].title_kk == "Аралас тақырыптар"


def test_levels_are_kept_apart_and_every_task_is_used_once():
    tasks = refs("A1", "Sport", 5) + refs("A2", "Sport", 6) + refs("A2", "Clothes", 2)

    units = build_draft(tasks)

    assert [(u.level, u.order) for u in units] == [("A1", 1), ("A2", 1), ("A2", 2)]
    used = [m.task_id for u in units for m in u.missions]
    assert sorted(used) == sorted(t.task_id for t in tasks)


def test_the_build_is_deterministic():
    tasks = refs("A1", "Sport", 6) + refs("A1", "Clothes", 3) + refs("A1", "Town & places", 5)

    assert build_draft(tasks) == build_draft(list(reversed(tasks)))


def test_unknown_theme_still_gets_a_unit_with_the_english_name():
    units = build_draft(refs("A1", "Space travel", 5))

    assert units[0].title_kk == "Space travel" and units[0].theme == "Space travel"
