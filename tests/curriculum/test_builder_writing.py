from app.modules.curriculum.builder import ItemRef, build_draft, place_comprehension, place_writing
from tests.curriculum.test_builder_comprehension import ITEMS, refs


def writing(item_id, level="A1", stems=()):
    return ItemRef("writing", item_id, level, frozenset(stems))


def kinds(unit):
    return [m.kind for m in unit.missions]


def test_each_unit_gets_its_best_fitting_writing_task_before_the_checkpoint():
    units = place_comprehension(
        build_draft(refs("A1", "Food & drink", 5) + refs("A1", "Sport", 5)), ITEMS, {}
    )
    stems = {("A1", "Food & drink"): frozenset({"apple", "cook"}), ("A1", "Sport"): frozenset({"ball"})}
    placed = place_writing(
        units, [writing("W-A1-01", stems={"ball"}), writing("W-A1-02", stems={"cook", "apple"})], stems
    )
    food, sport = sorted(placed, key=lambda u: u.theme)
    assert kinds(food)[-2:] == ["writing", "checkpoint"]
    assert food.missions[-2].writing_id == "W-A1-02"
    assert sport.missions[-2].writing_id == "W-A1-01"
    assert kinds(food) == ["task", "task", "listening", "task", "task", "reading", "writing", "checkpoint"]


def test_a_writing_task_is_used_once_per_level():
    units = build_draft(refs("A1", "Food & drink", 5) + refs("A1", "Sport", 5) + refs("A2", "Travel", 5))
    placed = place_writing(units, [writing("W-A1-01"), writing("W-A2-01", level="A2")], {})
    ids = [m.writing_id for u in placed for m in u.missions if m.kind == "writing"]
    assert sorted(ids) == ["W-A1-01", "W-A2-01"]
    assert sum("writing" in kinds(u) for u in placed if u.level == "A1") == 1
