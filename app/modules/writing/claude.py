"""Claude grader for writing: our prompt (prompt.py), structured output, and the same checks as the speaking
grader (a refusal or a rude word in the feedback is a retryable failure). The report builder re-checks every
quote, score and topic afterwards."""

import logging
from typing import Literal

import anthropic
from pydantic import BaseModel

from app.core.config import Settings
from app.modules.assessment.claude import FALLBACK_BETA
from app.modules.assessment.safety import contains_profanity
from app.modules.writing.ports import WritingGradeInput, WritingGrader, WritingGradingFailed
from app.modules.writing.prompt import system_prompt, user_message
from app.modules.writing.scoring import GraderResult
from app.modules.writing.stub import StubWritingGrader

logger = logging.getLogger("uyren.writing")
MAX_TOKENS = 16_000
Severity = Literal["none", "minor", "serious", "lost"]


class SubOut(BaseModel):
    code: str
    score: float
    why: str


class SentenceOut(BaseModel):
    O5: Severity
    V2: Severity
    V3: Severity
    G2: Severity
    G3: Severity


class CorrectionOut(BaseModel):
    original: str
    suggestion: str
    type: Literal["grammar", "vocabulary", "spelling", "punctuation", "style"]
    sub: str
    severity: Literal["minor", "serious"]
    explanation: str
    topic_id: str | None


class PraiseOut(BaseModel):
    original: str
    comment: str


class PriorityOut(BaseModel):
    text: str
    topic_id: str | None


class WritingGradeOut(BaseModel):
    off_topic: bool
    unsafe: bool
    points_covered: list[bool]
    d_scores: list[SubOut]
    body_sentences: list[SentenceOut]
    corrections: list[CorrectionOut]
    praise: list[PraiseOut]
    summary: str
    strengths: list[str]
    priorities: list[PriorityOut]
    improved_text: str


def _result(out: WritingGradeOut) -> GraderResult:
    return GraderResult(
        off_topic=out.off_topic,
        unsafe=out.unsafe,
        points_covered=list(out.points_covered),
        d_scores={s.code: (s.score, s.why) for s in out.d_scores},
        sentences=[dict(s.model_dump()) for s in out.body_sentences],
        corrections=[c.model_dump() for c in out.corrections],
        praise=[p.model_dump() for p in out.praise],
        summary=out.summary,
        strengths=list(out.strengths),
        priorities=[p.model_dump() for p in out.priorities],
        improved_text=out.improved_text,
    )


def _rude(out: WritingGradeOut) -> bool:
    texts = [out.summary, *out.strengths, *(s.why for s in out.d_scores)]
    texts += [t for c in out.corrections for t in (c.explanation, c.suggestion)]
    texts += [p.comment for p in out.praise] + [out.improved_text]
    texts += [p.text for p in out.priorities]
    return any(contains_profanity(t) for t in texts if t)


class ClaudeWritingGrader:
    name = "uyren-writing-v1"

    def __init__(self, client: anthropic.AsyncAnthropic, model: str) -> None:
        self._client = client
        self._model = model

    async def grade(self, data: WritingGradeInput) -> GraderResult:
        response = await self._client.beta.messages.parse(
            model=self._model,
            max_tokens=MAX_TOKENS,
            system=[
                {"type": "text", "text": system_prompt(data.lang), "cache_control": {"type": "ephemeral"}}
            ],
            messages=[{"role": "user", "content": user_message(data)}],
            output_format=WritingGradeOut,
            betas=[FALLBACK_BETA],
            fallbacks="default",  # a safety decline is retried on a fallback model within the same call
        )
        if response.stop_reason in ("refusal", "max_tokens") or response.parsed_output is None:
            logger.warning("Writing grader gave no usable result (stop_reason=%s)", response.stop_reason)
            raise WritingGradingFailed(f"no usable grade: {response.stop_reason}")
        if _rude(response.parsed_output):
            raise WritingGradingFailed("the feedback text failed the safety check")
        return _result(response.parsed_output)


def build_writing_grader(settings: Settings) -> WritingGrader:
    """Claude when a key is set, else the stub (provisional reports without corrections)."""
    if settings.anthropic_api_key is None:
        return StubWritingGrader()
    client = anthropic.AsyncAnthropic(
        api_key=settings.anthropic_api_key.get_secret_value(), timeout=120.0, max_retries=1
    )
    return ClaudeWritingGrader(client, settings.grader_model)
