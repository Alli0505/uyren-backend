"""Swear-word check used by Writing and by the graders' own feedback text (owner's list: `profanity.py`)."""

from app.modules.assessment.profanity import contains_profanity

__all__ = ["contains_profanity"]
