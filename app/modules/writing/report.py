"""Builds the report in tilmate's format (guide §4.4) from a grader's judgements, after checking them (§4.3):
D scores on the 0/0.1/0.2/0.3 grid, every quote found in the text (UTF-16 spans), praise never on a corrected
phrase, grammar topics only from the offered list, at most 12 corrections."""

import re
from typing import Any

from app.modules.assessment.spans import SpanFinder
from app.modules.content.writing_models import WritingReference, WritingTask
from app.modules.library.repository import GrammarTopic
from app.modules.writing.checks import word_count
from app.modules.writing.scoring import (
    ACCURACY_CODES,
    SEVERITY_WEIGHT,
    SUB_MAX,
    GraderResult,
    accuracy,
    band_for,
    c1,
    c5,
    g4,
    snap_d,
)

# tilmate grades out of 6 (4 criteria × 5 sub-criteria × 0.3). Learners see every text out of 10:
# 2.5 a criterion, 0.5 a sub-criterion. The model still judges on tilmate's grid; only the report scales.
TILMATE_MAX_TOTAL = 6
MAX_TOTAL = 10
SCALE = MAX_TOTAL / TILMATE_MAX_TOTAL
MAX_CORRECTIONS = 12
MAX_PRAISE = 5
CRITERIA = ("content", "organisation", "vocabulary", "grammar")
# A correction whose sub-criterion the grader got wrong goes where its type belongs.
SUB_BY_TYPE = {"grammar": "G2", "vocabulary": "V2", "spelling": "V3", "punctuation": "O5"}
_SENTENCES = re.compile(r"[.!?\n]+")

WHY = {
    "C1": {
        "en": "Task points covered: {done} of {all}.",
        "ru": "Раскрыто пунктов задания: {done} из {all}.",
        "kk": "Тапсырманың {all} пунктінің {done}-і ашылды.",
    },
    "C5": {
        "en": "{words} words; the task asks for {lo}–{hi}.",
        "ru": "{words} слов при норме {lo}–{hi}.",
        "kk": "{lo}–{hi} сөз нормасында {words} сөз.",
    },
    "accuracy": {
        "en": "Sentences without this kind of mistake: {clean} of {all}.",
        "ru": "Предложений без ошибок этого вида: {clean} из {all}.",
        "kk": "Осы түрдегі қатесіз сөйлемдер: {all}-тің {clean}-і.",
    },
    "G4": {
        "en": "Grammar topics with repeated mistakes: {n}.",
        "ru": "Тем грамматики с повторяющимися ошибками: {n}.",
        "kk": "Қайталанған қателері бар грамматика тақырыптары: {n}.",
    },
}


def sentence_count(text: str) -> int:
    return sum(1 for part in _SENTENCES.split(text) if word_count(part))


# tilmate's band labels come in Russian and Kazakh only; these are ours, for an English report.
BAND_LABELS_EN = {"above": "Above {L}", "at": "Level {L}", "almost": "Almost {L}", "below": "Not yet {L}"}


def _name(row: dict[str, Any], lang: str) -> str | None:
    """A criterion's name. tilmate names them in Russian and Kazakh; an English report shows the English
    name when the data has one, else the Kazakh one: a row with no label says nothing."""
    if lang == "en":
        return str(row.get("name_en") or row.get("name_kk") or row.get("name_ru") or row.get("code") or "")
    return str(row.get(f"name_{lang}") or row.get("name_ru") or row.get("code") or "")


def _topic_name(topic: GrammarTopic | None, lang: str) -> str | None:
    if topic is None:
        return None
    if lang == "en":
        return topic.name_en or None
    return topic.name_kk if lang == "kk" and topic.name_kk else topic.name_ru


def _located_corrections(
    text: str, result: GraderResult, codes: dict[str, str], topics: dict[str, GrammarTopic], lang: str
) -> tuple[list[dict[str, Any]], SpanFinder]:
    finder = SpanFinder([(1, text)])
    found: list[dict[str, Any]] = []
    for raw in result.corrections:
        if len(found) >= MAX_CORRECTIONS:
            break
        span = finder.find(str(raw.get("original") or ""))
        if span is None:
            continue
        kind = str(raw.get("type") or "")
        sub = str(raw.get("sub") or "")
        if sub not in codes:
            sub = SUB_BY_TYPE.get(kind, "V2")
        topic = topics.get(str(raw.get("topic_id"))) if raw.get("topic_id") else None
        found.append(
            {
                "start": span.start,
                "end": span.end,
                "original": span.original,
                "suggestion": str(raw.get("suggestion") or ""),
                "type": kind,
                "sub": sub,
                "criterion": codes[sub],
                "severity": str(raw.get("severity") or "minor"),
                "explanation": str(raw.get("explanation") or ""),
                "topic_id": topic.id if topic else None,
                "topic_name": _topic_name(topic, lang),
            }
        )
    return found, finder


def _located_praise(finder: SpanFinder, result: GraderResult) -> list[dict[str, Any]]:
    praise: list[dict[str, Any]] = []
    for raw in result.praise[:MAX_PRAISE]:
        span = finder.find(str(raw.get("original") or ""))  # never on a phrase a correction took
        if span is not None:
            praise.append(
                {
                    "start": span.start,
                    "end": span.end,
                    "original": span.original,
                    "comment": raw.get("comment", ""),
                }
            )
    return praise


def _measured(
    code: str, text: str, task: dict[str, Any], result: GraderResult, corrections: list[dict], lang: str
) -> tuple[float, list[str]]:
    if code == "C1":
        # One verdict per task point, whatever the model returned: missing ones are not covered.
        points = len(task.get("points_en") or []) or len(result.points_covered)
        covered = (list(result.points_covered) + [False] * points)[:points]
        return c1(covered), [WHY["C1"][lang].format(done=sum(covered), all=len(covered))]
    if code == "C5":
        words, lo, hi = word_count(text), int(task.get("words_min") or 0), int(task.get("words_max") or 0)
        return c5(words, lo, hi), [WHY["C5"][lang].format(words=words, lo=lo, hi=hi)]
    if code in ACCURACY_CODES:
        clean = sum(1 for s in result.sentences if SEVERITY_WEIGHT.get(s.get(code, "none"), 1.0) == 1.0)
        why = WHY["accuracy"][lang].format(clean=clean, all=len(result.sentences))
        return accuracy(result.sentences, code), [why]
    if code == "G4":
        score = g4(corrections)
        repeated = (0.3, 0.2, 0.1, 0.0).index(score)
        return score, [WHY["G4"][lang].format(n=repeated if score else "3+")]
    return 0.0, []


def _band_label(ref: WritingReference, band: str, level: str, lang: str) -> str:
    row = next((b for b in ref.bands if b.get("band") == band), {})
    fallback = BAND_LABELS_EN.get(band, band) if lang == "en" else row.get("label_ru") or band
    return str(row.get(f"label_{lang}") or fallback).replace("{L}", level)


def build_report(
    text: str,
    task: WritingTask,
    ref: WritingReference,
    result: GraderResult,
    lang: str,
    grader: str,
    topics: dict[str, GrammarTopic],
) -> dict[str, Any]:
    payload = task.payload
    codes = {str(r["code"]): str(r["criterion"]) for r in ref.rubric}
    corrections, finder = _located_corrections(text, result, codes, topics, lang)
    criteria: dict[str, list[dict[str, Any]]] = {c: [] for c in CRITERIA}
    for row in ref.rubric:
        code, kind = str(row["code"]), str(row["kind"])
        if kind == "M":
            score, why = _measured(code, text, payload, result, corrections, lang)
        else:
            raw, reason = result.d_scores.get(code, (0.0, ""))
            score, why = snap_d(float(raw)), [reason] if reason else []
        criteria.setdefault(str(row["criterion"]), []).append(
            {
                "code": code,
                "name": _name(row, lang),
                "kind": kind,
                "max": round(SUB_MAX * SCALE, 2),
                "score": round(score * SCALE, 2),
                "why": why,
                "corrections": [i for i, c in enumerate(corrections) if c["sub"] == code],
            }
        )
    scores = {c: round(sum(s["score"] for s in subs), 2) for c, subs in criteria.items()}
    total = round(sum(scores.values()), 2)
    band = band_for(total / SCALE)  # tilmate's floors are on its own scale
    return {
        "status": "graded",
        "task_id": task.id,
        "level": task.level,
        "lang": lang,
        "word_count": word_count(text),
        "sentence_count": sentence_count(text),
        "max_total": MAX_TOTAL,
        "total": total,
        "band": band,
        "band_label": _band_label(ref, band, task.level, lang),
        "scores": scores,
        "summary": result.summary,
        "criteria": criteria,
        "strengths": list(result.strengths),
        "corrections": corrections,
        "praise": _located_praise(finder, result),
        "priorities": [
            {
                "text": str(p.get("text") or ""),
                "topic_id": p.get("topic_id") if p.get("topic_id") in topics else None,
                "topic_name": _topic_name(topics.get(str(p.get("topic_id"))), lang),
            }
            for p in result.priorities[:3]
        ],
        "improved_text": result.improved_text,
        "grader": grader,
        "provisional": True,
    }
