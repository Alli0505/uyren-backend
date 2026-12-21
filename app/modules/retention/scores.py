"""What is left of a report once its learner's content is erased (docs/retention-v1.md).

Lists what stays, never what goes: a field added to a report later is erased unless it is named here. Only
numbers, ids and grading labels belong here, nothing a learner said or wrote and nothing said about it."""

from typing import Any

SPEAKING_FIELDS = (
    "status",
    "grader",
    "provisional",
    "version",
    "level",
    "total",
    "max_total",
    "band",
    "nicely_done",  # skill ids
    "to_improve",  # skill ids
)
AREA_FIELDS = ("id", "score", "max", "not_scored")
WRITING_FIELDS = (
    "status",
    "grader",
    "provisional",
    "task_id",
    "level",
    "lang",
    "total",
    "max_total",
    "band",
    "band_label",
    "scores",  # criterion → score
)


def _only(source: dict[str, Any], fields: tuple[str, ...]) -> dict[str, Any]:
    return {field: source[field] for field in fields if field in source}


def speaking_scores(report: dict[str, Any]) -> dict[str, Any]:
    areas = [_only(area, AREA_FIELDS) for area in report.get("areas") or [] if isinstance(area, dict)]
    return {**_only(report, SPEAKING_FIELDS), "areas": areas}


def writing_scores(report: dict[str, Any]) -> dict[str, Any]:
    return _only(report, WRITING_FIELDS)
