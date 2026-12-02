"""Grades without a model, so development and tests never need a key: points covered by keyword, every D
sub-criterion 0.2, no corrections. Reports from it are marked with its name."""

import re

from app.modules.writing.ports import WritingGradeInput
from app.modules.writing.report import sentence_count
from app.modules.writing.scoring import GraderResult

STUB_D_SCORE = 0.2
_WORD = re.compile(r"[a-z]{4,}")
COPY = {
    "ru": {
        "summary": "Текст отправлен и посчитан. Подробный отзыв появится, когда подключим проверку ИИ.",
        "strength": "Вы написали текст по заданию — это главное.",
        "why": "Предварительная оценка без ИИ.",
        "priority": "Перечитайте задание и проверьте, что каждый пункт раскрыт.",
    },
    "kk": {
        "summary": "Мәтін жіберілді және есептелді. Толық пікір ЖИ тексеруі қосылғанда шығады.",
        "strength": "Сіз тапсырма бойынша мәтін жаздыңыз — бұл ең бастысы.",
        "why": "ЖИ-сіз алдын ала баға.",
        "priority": "Тапсырманы қайта оқып, әр пункт ашылғанын тексеріңіз.",
    },
}


class StubWritingGrader:
    name = "stub-writing-v1"

    async def grade(self, data: WritingGradeInput) -> GraderResult:
        words = set(_WORD.findall(data.text.lower()))
        points = [str(p) for p in data.task.get("points_en") or []]
        copy = COPY.get(data.lang, COPY["ru"])
        return GraderResult(
            off_topic=False,
            unsafe=False,
            points_covered=[bool(set(_WORD.findall(p.lower())) & words) for p in points],
            d_scores={str(r["code"]): (STUB_D_SCORE, copy["why"]) for r in data.rubric_d},
            sentences=[{} for _ in range(sentence_count(data.text))],
            summary=copy["summary"],
            strengths=[copy["strength"]],
            priorities=[{"text": copy["priority"], "topic_id": None}],
            improved_text=data.text,
        )
