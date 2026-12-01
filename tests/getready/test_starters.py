import json
from importlib import resources

from app.modules.getready.starters import starters_for

_ALL = ("A1", "A2", "B1", "B2", "C1")
TYPE_LEVELS: dict[str, tuple[str, ...]] = {
    "voice_message": _ALL,
    "experience": ("A2", "B1", "B2", "C1"),
    "describe": ("A1", "A2", "B1", "B2"),
    "plan": ("A2", "B1", "B2", "C1"),
    "about_me": ("A1", "A2", "B1"),
    "at_a_place": ("A1", "A2", "B1"),
    "instructions": ("A2", "B1", "B2"),
    "opinion": ("B1", "B2", "C1"),
    "short_talk": ("B1", "B2", "C1"),
    "ask": ("A1", "A2"),
    "data": ("B2", "C1"),
    "problem": ("B2", "C1"),
    "pros_cons": ("B2", "C1"),
    "person": ("A1",),
    "persuade": ("C1",),
    "choose": ("A1",),
    "preferences": ("A2",),
    "compare": ("A2",),
    "show_way": ("A1",),
    "explain": ("C1",),
    "likes": ("A1",),
    "my_day": ("A1",),
    "story": ("B1",),
}


def test_the_list_covers_50_entries():
    # Every type × level among the live tilmate tasks (checked on the copy, 1 Dec 2026).
    assert sum(len(v) for v in TYPE_LEVELS.values()) == 50


def test_every_live_type_and_level_has_starters():
    for task_type, levels in TYPE_LEVELS.items():
        for level in levels:
            starters = starters_for(task_type, level)
            assert 4 <= len(starters) <= 6, (task_type, level)
            for s in starters:
                assert s.en.strip() and s.kk.strip() and s.ru.strip(), (task_type, level, s)


def test_unknown_type_has_none():
    assert starters_for("dance", "A1") == ()
    assert starters_for("plan", "A1") == ()


def test_file_has_no_unused_entries():
    raw = json.loads(resources.files("app.modules.getready").joinpath("starters.json").read_text("utf-8"))
    for task_type, by_level in raw.items():
        assert task_type in TYPE_LEVELS, task_type
        assert set(by_level) <= set(TYPE_LEVELS[task_type]), task_type
