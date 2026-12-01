"""What is copied from tilmate, and how each source is keyed, filtered and versioned."""

from dataclasses import dataclass

WEEKLY = "weekly"  # no version signal from tilmate: refreshed once a (ISO) week, or on demand
CONTENT_VERSION = "content_version"  # tilmate's /version, changes with any Listening/Reading edit


@dataclass(frozen=True)
class Source:
    name: str
    path: str
    key: str
    order: str
    topic: str | None
    versioned_by: str
    page_size: int = 1000  # tilmate's maximum rows per request


SOURCES = {
    s.name: s
    for s in (
        Source("grammar_topics", "/grammar_topics", "topic_id", "level_ord,topic_ord", "topic_id", WEEKLY),
        Source("grammar_items", "/grammar_items", "id", "id", "topic_id", WEEKLY, page_size=500),
        Source("vocab_words", "/vocab_words", "id", "id", "topic", WEEKLY),
        Source("listening", "/listening_full", "id", "id", None, CONTENT_VERSION, page_size=50),
        Source("reading", "/reading_full", "id", "id", None, CONTENT_VERSION, page_size=50),
    )
}
