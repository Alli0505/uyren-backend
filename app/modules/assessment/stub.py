"""Stand-in grader until Claude is configured: scores only what can be measured honestly (six skills).

Cover from the points said, fluency from English words a second, vocabulary from different words per turn;
grammar cannot be measured without a model, so it is `not_scored`. Pronunciation and intonation come from the
speech scorer. `fallback_texts` also gives the report's texts for a skill the grader wrote nothing for.
Kazakh and Russian texts are drafts for native-speaker review; English ones use simple (A2) words.
"""

import re

from app.modules.assessment.ports import GradeInput, GradeOutput
from app.modules.assessment.report import AREA_MAX, GOOD_SHARE, WEAK_SHARE, Area, SkillText, tier_share

_WORD = re.compile(r"[A-Za-z']+")
WORDS_PER_SECOND = {"A1": 0.8, "A2": 1.0, "B1": 1.3, "B2": 1.6, "C1": 2.0}
DISTINCT_WORDS_PER_TURN = {"A1": 4, "A2": 6, "B1": 8, "B2": 10, "C1": 12}

# skill → ((kk, ru, en) praise, (kk, ru, en) next step for a middle score, (…) next step for a low one)
NOTES = {
    "cover": (
        ("Барлық тапсырманы орындадыңыз.", "Вы выполнили всё задание.", "You did the whole task."),
        (
            "Келесіде қалған тармақтарды да айтып көріңіз.",
            "В следующий раз скажите и остальные пункты.",
            "Next time, say the other points too.",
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
            "Келесіде кідірісті азайтып көріңіз.",
            "В следующий раз попробуйте делать меньше пауз.",
            "Next time, try to stop less often.",
        ),
        (
            "Толық сөйлеммен, ұзағырақ жауап беріп көріңіз.",
            "Попробуйте отвечать длиннее, полными предложениями.",
            "Try to give longer answers in full sentences.",
        ),
    ),
    "vocabulary": (
        ("Сөз қорыңыз бай.", "Разнообразная лексика.", "You used many different words."),
        ("Жаңа сөздерді қосып көріңіз.", "Добавляйте новые слова.", "Try to add new words."),
        (
            "Әр жауапқа бір-екі жаңа сөз қосып көріңіз.",
            "Добавляйте в каждый ответ одно-два новых слова.",
            "Try to add one or two new words to each answer.",
        ),
    ),
    "grammar": (
        ("Сөйлемдеріңіз түсінікті.", "Ваши предложения понятны.", "Your sentences are clear."),
        (
            "Түзетулерді қарап, сол сөйлемдерді қайта айтыңыз.",
            "Посмотрите исправления и скажите эти предложения ещё раз.",
            "Look at the fixes and say those sentences again.",
        ),
        (
            "Қысқа, толық сөйлемдермен сөйлеп көріңіз.",
            "Попробуйте говорить короткими полными предложениями.",
            "Try to speak in short, full sentences.",
        ),
    ),
    "pronunciation": (
        (
            "Дыбысталуыңыз анық, тыңдауға жеңіл.",
            "Произношение чёткое, вас легко понимать.",
            "Your pronunciation is clear and easy to understand.",
        ),
        (
            "Белгіленген сөздерді тағы айтып көріңіз.",
            "Повторите отмеченные слова ещё раз.",
            "Say the marked words one more time.",
        ),
        (
            "Белгіленген сөздерді баяу, анық айтып көріңіз.",
            "Попробуйте медленно и чётко сказать отмеченные слова.",
            "Try to say the marked words slowly and clearly.",
        ),
    ),
    "intonation": (
        (
            "Даусыңыз табиғи, мәнерлі естіледі.",
            "Интонация естественная и живая.",
            "Your voice sounds natural and lively.",
        ),
        (
            "Маңызды сөздерді сәл күштірек айтып көріңіз.",
            "Выделяйте голосом важные слова.",
            "Say the important words a little stronger.",
        ),
        (
            "Сөйлем соңында дауысты төмендетіп көріңіз.",
            "Попробуйте понижать голос в конце предложения.",
            "Try to let your voice go down at the end of a sentence.",
        ),
    ),
}
TITLES = {  # (kk, ru, en) praise title, improve title
    "cover": (
        ("Тапсырма", "Задание", "The task"),
        ("Тапсырманы толық орындау", "Всё задание", "The whole task"),
    ),
    "fluency": (("Еркін сөйлеу", "Беглость", "Easy speaking"), ("Қарқын", "Темп", "Your speed")),
    "vocabulary": (("Сөз қоры", "Словарь", "Your words"), ("Жаңа сөздер", "Новые слова", "New words")),
    "grammar": (
        ("Грамматика", "Грамматика", "Grammar"),
        ("Сөйлем құрау", "Построение фраз", "Building sentences"),
    ),
    "pronunciation": (
        ("Дыбысталу", "Произношение", "Pronunciation"),
        ("Анық айту", "Чёткость", "Clear words"),
    ),
    "intonation": (("Интонация", "Интонация", "Intonation"), ("Дауыс әуені", "Мелодия речи", "Your voice")),
}
LANGS = ("kk", "ru", "en")


def _tier(score: float | None) -> int:
    if score is None:
        return 1
    share = tier_share(score)
    return 0 if share >= GOOD_SHARE else 1 if share >= WEAK_SHARE else 2


def fallback_texts(skill: str, score: float | None) -> dict[str, SkillText]:
    """General texts by score tier, for a skill the grader wrote nothing for."""
    praise, *steps = NOTES[skill]
    step = steps[1] if _tier(score) == 2 else steps[0]
    titles = TITLES[skill]
    return {
        lang: SkillText(
            praise_title=titles[0][i], praise=praise[i], improve_title=titles[1][i], improve=step[i]
        )
        for i, lang in enumerate(LANGS)
    }


def _words(text: str) -> list[str]:
    return [w.lower() for w in _WORD.findall(text)]


def _area(area_id: str, ratio: float) -> Area:
    return Area(id=area_id, score=round(min(1.0, max(0.0, ratio)) * AREA_MAX, 1))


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
            _area("cover", covered / points),
            _area("fluency", rate / WORDS_PER_SECOND.get(level, 1.0)),
            _area("vocabulary", distinct_per_turn / DISTINCT_WORDS_PER_TURN.get(level, 6)),
            Area(id="grammar", score=None, not_scored=True),  # nothing honest to measure it by
        ]
        return GradeOutput(
            grader=self.name,
            areas=areas,
            texts={a.id: fallback_texts(a.id, a.score) for a in areas if a.score is not None},
            corrections=[],
            praise_kk="Жарайсыз! Миссияны аяқтадыңыз.",
            praise_ru="Отлично! Вы прошли миссию.",
            praise_en="Well done! You finished the mission.",
            practise_words=[],
            points_covered=tuple(p.id for p in data.script.points[:covered]) if recorded else None,
        )
