"""Stand-in grader until Claude Sonnet is configured: scores only what can be measured honestly.

Kazakh and Russian notes are drafts for native-speaker review. English notes use simple (A2) words.
"""

import re

from app.modules.assessment.ports import GradeInput, GradeOutput
from app.modules.assessment.report import AREA_MAX, GOOD_SHARE, WEAK_SHARE, Area, tier_share

_WORD = re.compile(r"[A-Za-z']+")
WORDS_PER_SECOND = {"A1": 0.8, "A2": 1.0, "B1": 1.3, "B2": 1.6, "C1": 2.0}
DISTINCT_WORDS_PER_TURN = {"A1": 4, "A2": 6, "B1": 8, "B2": 10, "C1": 12}

# (kk, ru, en) per tier, best first.
NOTES = {
    "task": (
        ("Барлық тапсырманы орындадыңыз.", "Вы выполнили всё задание.", "You did the whole task."),
        (
            "Тапсырманың көп бөлігін орындадыңыз. Келесіде қалған тармақтарды да айтып көріңіз.",
            "Большая часть задания выполнена. В следующий раз скажите и остальные пункты.",
            "You did most of the task. Next time, say the other points too.",
        ),
        (
            "Келесіде карточкадағы әр тармақты айтып көріңіз.",
            "В следующий раз пройдите каждый пункт карточки.",
            "Next time, try to say every point on the card.",
        ),
    ),
    "fluency": (
        (
            "Еркін, жақсы қарқынмен сөйледіңіз.",
            "Вы говорили свободно и в хорошем темпе.",
            "You spoke easily and at a good speed.",
        ),
        (
            "Жақсы. Келесіде кідірісті азайтып көріңіз.",
            "Хорошо. В следующий раз попробуйте делать меньше пауз.",
            "Good. Next time, try to stop less often.",
        ),
        (
            "Толық сөйлеммен, ұзағырақ жауап беріп көріңіз.",
            "Попробуйте отвечать длиннее, полными предложениями.",
            "Try to give longer answers in full sentences.",
        ),
    ),
    "language": (
        ("Сөз қорыңыз бай.", "Разнообразная лексика.", "You used many different words."),
        (
            "Жақсы. Жаңа сөздерді қосып көріңіз.",
            "Хорошо. Добавляйте новые слова.",
            "Good. Try to add new words.",
        ),
        (
            "Әр жауапқа бір-екі жаңа сөз қосып көріңіз.",
            "Добавляйте в каждый ответ одно-два новых слова.",
            "Try to add one or two new words to each answer.",
        ),
    ),
}


def _words(text: str) -> list[str]:
    return [w.lower() for w in _WORD.findall(text)]


def _area(area_id: str, ratio: float, tier: int | None = None) -> Area:
    score = round(min(1.0, max(0.0, ratio)) * AREA_MAX, 1)
    if tier is None:
        share = tier_share(score)
        tier = 0 if share >= GOOD_SHARE else 1 if share >= WEAK_SHARE else 2
    note_kk, note_ru, note_en = NOTES[area_id][tier]
    return Area(id=area_id, score=score, note_kk=note_kk, note_ru=note_ru, note_en=note_en)


def _estimated_points(data: GradeInput) -> int:
    """One recorded answer has no turn per point: without a model, a level-length stretch of English per point
    is the honest guess."""
    words = sum(len(_words(t.text)) for t in data.turns if t.english)
    return min(len(data.script.points), words // max(data.script.min_words, 1))


class StubGrader:
    name = "stub-v1"

    async def grade(self, data: GradeInput) -> GradeOutput:
        level = data.script.level
        points = len(data.script.points) or 1
        recorded = all(t.point_id is None for t in data.turns)
        covered = _estimated_points(data) if recorded else len({t.point_id for t in data.turns if t.covered})
        english = [t for t in data.turns if t.english]
        words = [w for t in english for w in _words(t.text)]
        seconds = sum(t.duration_ms for t in english) / 1000
        rate = len(words) / seconds if seconds else 0.0
        distinct_per_turn = len(set(words)) / len(english) if english else 0.0

        areas = [
            # "All done" only when every point is covered; otherwise the note names what is left.
            _area(
                "task", covered / points, tier=0 if covered >= points else 1 if covered / points >= 0.5 else 2
            ),
            _area("fluency", rate / WORDS_PER_SECOND.get(level, 1.0)),
            _area("language", distinct_per_turn / DISTINCT_WORDS_PER_TURN.get(level, 6)),
            Area(id="pronunciation", score=None, not_scored=True),
        ]
        return GradeOutput(
            grader=self.name,
            areas=areas,
            corrections=[],
            praise_kk="Жарайсыз! Миссияны аяқтадыңыз.",
            praise_ru="Отлично! Вы прошли миссию.",
            praise_en="Well done! You finished the mission.",
            practise_words=[],
            points_covered=tuple(p.id for p in data.script.points[:covered]) if recorded else None,
        )
