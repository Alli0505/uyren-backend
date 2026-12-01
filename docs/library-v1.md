# Library v1 — our copy of tilmate's practice content

tilmate serves grammar, vocabulary, listening and reading read-only at `https://api.tilmate.kz/v1/`, limited to
20 requests a second per address. Every learner would share our server's address, so the API never sends
learners to tilmate: it copies the content into `library_items` and serves from there. Audio files are the
exception: their URLs point at tilmate's media server, which allows caching them forever (`?v=<hash>`).

## What is copied

| `source` | tilmate view | Key | `topic` column | Refreshed | Size (30 Nov 2026) |
|---|---|---|---|---|---|
| `grammar_topics` | `/grammar_topics` | `topic_id` | `topic_id` | weekly | 187 rows |
| `grammar_items` | `/grammar_items` | `id` | `topic_id` | weekly | 59,329 rows (~155 MB JSON) |
| `vocab_words` | `/vocab_words` | `id` | `topic` (FD, TR …) | weekly | 14,543 rows |
| `listening` | `/listening_full` | `id` | — | when `/version` `content_version` changes | 150 tasks |
| `reading` | `/reading_full` | `id` | — | when `content_version` changes | 505 rows |

Each row keeps tilmate's JSON as served (`payload`) plus `level` and `topic` for filtering. Grammar and
vocabulary have no version signal, so they refresh once an ISO week (`week-2026-49`).

## How a sync works

- Page by page (tilmate's limit is 1,000 rows; grammar uses 500, listening/reading 50), all in one transaction.
- Only rows whose content hash changed are rewritten; a row back after being retired is revived.
- Rows tilmate no longer returns are retired (`retired_at`), never deleted: a learner's old answer may point at
  them. More than a fifth of a source retired at once, or an empty answer, is refused and nothing is kept, unless
  forced after a human has checked.
- One failing source is logged; the others still sync.

Runs nightly in the worker at 02:30 Almaty (`sync_library_job`, 30 min limit), or by hand:

```
uv run python -m scripts.content library            # every source whose version changed
uv run python -m scripts.content library --force    # every source now, retirement guard off
uv run python -m scripts.content library listening  # one source now
```

## Links between sources

- A speaking task's `theme` uses the vocabulary topic names ("Food & drink" = `FD`): the words a task needs.
- Report corrections and next steps carry a grammar `topic_id` (`docs/answers-v1.md`): the exercises to practise.
