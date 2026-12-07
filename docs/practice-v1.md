# Practice v1: the fix loop (grammar and words after a report)

Status: built, 1 Dec 2026 (backend; app in uyren-mobile `lib/features/practice/`). Project 1 of 4 in "the other skills around speaking" (next: Get ready, listening and
reading missions, writing missions).

## Why

Uyren is for getting better at speaking. Grammar, vocabulary, listening, reading and writing support it, and they
are important in their own right: the learner sees progress in each of them in Прогресс.

A report already tells the learner what to fix (corrections and next steps carry a tilmate grammar `topic_id`,
`docs/answers-v1.md`), and the warm-up already brings yesterday's fixes back to be said again
(`docs/detours-v1.md`). What is missing is the step in between: practising the rule behind a mistake, and keeping
the words the report pointed at. The fix loop adds that step, right where the mistake is, and folds the review into
the one daily warm-up learners already open.

## Goals

- From any correction or next step with a grammar topic, one tap opens a short practice set on that topic, at the
  learner's level, with instant feedback in their language (kk or ru).
- Words the report points at (words to practise, words Azure flagged) go into the learner's own word list and come
  back for review.
- The daily warm-up becomes one short mixed review: fixes to say again (as now), due words, and a mini-set on the
  weakest grammar topic.
- Прогресс shows grammar and vocabulary progress with honest numbers, and offers "practise a topic" for deliberate
  drilling.

## Non-goals (v1)

- Grammar or vocabulary as path missions (decided: they live before, after and the day after a mission).
- Get ready, listening, reading, writing (later projects).
- Teaching pages for a topic (rule explanations beyond what each exercise's feedback says).
- Words the report names that are not in the tilmate word list (skipped in v1).

## Anti-goals

- A practice set must never use up the daily free mission or need Plus beyond what the mission itself needs:
  one subscription covers everything, and supporting practice is part of the mission.
- No AI cost per exercise.
- Never shame: no red, no "wrong!" — the same tone rules as the report (positive first, one next step).
- Do not turn the warm-up into homework: it stays short (about 2 minutes).

## Decisions taken with the owner

- Delivery: "practise right where the mistake is, and one daily review" (option 1 of 3, see Approaches).
- One subscription for everything; free learners have one daily mission whatever the skill; practice and warm-up
  belong to the mission and never count against it.
- Progress for every skill is shown in Прогресс; the grammar headline counts the current level only.
- Build order: fix loop → Get ready → listening and reading missions → writing missions.

## Approaches considered

1. **Practise right where the mistake is + one daily review (chosen).** «Жаттығу» on report items opens a 5-exercise
   set; results update topic mastery; report words join a word list; the warm-up mixes fixes, words and one grammar
   mini-set; Прогресс gets numbers and a topic list. Help appears where the need is and returns the next day.
2. A separate practice hub (a «Жаттығу» area listing weak topics and words). Easy to find for drillers, but another
   destination, and the link from "I said this wrong" to "fix it" is weaker.
3. Links only (report → topic exercises, no word list, no spaced review). Cheapest, but Прогресс numbers would mean
   little.

## What exists to build on

- `library_items` (`docs/library-v1.md`): 187 grammar topics (`source=grammar_topics`, payload `topic_id`, `level`,
  `category`, `topic_name_en/ru/kk`, `n_items`), 59,329 exercises (`source=grammar_items`, keyed by `topic_id`),
  14,543 words (`source=vocab_words`, `topic` = theme code, `english`, `russian`, `kazakh`, quiz pools).
- Grammar exercise formats (all markable without AI): `en_to_ru` 11,220 · `ru_to_en` 11,058 · `gap_choice` 10,885 ·
  `judge` 10,603 · `find_mistake` 9,001 · `type_form` 6,082 · `transform_choice_negative` 240 ·
  `transform_choice_question` 240. Each has `prompt`, `answer`, `options[]` (`text`, `is_correct`,
  `explanation_ru`, `rule_ru`), Kazakh fields when `kk_ready` (`prompt_kk`, `options_kk`, `rule_kk`, …),
  `accepted[]` for typed answers, `difficulty`, `offered`.
- `mistakes` table with `topic_id`, spaced review steps (3, 7, 21 days; "again" = 1 day), `GET /v1/warmup`,
  `POST` review (`app/modules/review/warmup.py`).
- Report fields `corrections[].topic_id`, `priorities[].topic_id`, `practise_words[]`, `pronunciation_words[]`.
- `GET /v1/progress` (`docs/progress-v1.md`) and the app's Прогресс tab.

## Design

### Exercise sets (backend, new module `app/modules/practice/`)

`GET /v1/practice/grammar/{topic_id}` → a set of 5 exercises.

- The topic must exist and be at or below the learner's level plus one (a B1 learner may open a B2 topic the grader
  named; never further). Else `404 topic_not_found`.
- Choice of items: only `offered` items; prefer formats with options; mix formats (no more than 2 of one format in a
  set); skip items the learner answered in the last 14 days when enough others exist; order by `difficulty`
  ascending so a set starts easy.
- Each item is sent with what the app needs to mark it on the phone: prompt, options with `is_correct`, explanation
  and rule in kk and ru (kk only when `kk_ready`; else ru), `accepted[]` for `type_form`. The app falls back to ru
  text when kk is missing, and says nothing about it.
- The set has an id (`set_id`, UUID) so results can be posted once.

`POST /v1/practice/grammar/{set_id}/results` with `[{item_id, answer}]`:

- The server marks each answer again from the library item (the phone's marking is for speed; the server's is what
  counts) and stores one `practice_attempts` row per item: user, item id, topic id, correct, at.
- Idempotent per `set_id`: a resend returns the same summary and stores nothing twice.
- Returns `{correct, total, topic: {mastery}}`.
- Typed answers (`type_form`) are compared after trimming, collapsing spaces, case-folding and treating straight and
  curly apostrophes alike, against `answer` and `accepted[]`.

### Topic mastery

A topic's state for a learner, computed from `practice_attempts` and speaking mistakes:

- `new`: no attempts.
- `practising`: some attempts.
- `mastered`: at least 8 of the last 10 attempts on the topic correct, spread over at least 2 different days.
- A mastered topic drops back to `practising` when a later speaking report has a correction with that topic, and its
  recent results restart from that moment: only attempts after the correction count towards mastering it again.
- Only marked exercise attempts count. Self-graded warm-up fix reviews ("right"/"again") do not move topic mastery.

Stored as a small `topic_progress` row per learner and topic (`state`, recent results, `days_practised`,
`mastered_at`, `updated_at`), updated in the same transaction as the attempts, and by the report pipeline when a
correction names the topic.

### Word list

New table `learner_words`: user, `word_id` (tilmate vocab id), `source` (`report`, later `get_ready`), `seen_at`,
`used_at` (first time the word appeared in one of the learner's transcripts), `known_at`, review `step` and
`next_review_at` (same steps as fixes: 3, 7, 21 days; again = 1 day).

- After a report is stored, `practise_words` and `pronunciation_words` are matched to `vocab_words` by
  case-folded `english`, preferring the task's theme (`topic`) and then the learner's level. Unmatched words are
  skipped in v1.
- "Used": after each graded answer, the transcript's words (case-folded, plus a simple -s/-es/-ed/-ing strip) are
  matched against the learner's list; matches set `used_at` once.
- "Known": answered right at the last review step.
- Review item for the warm-up: a recall card — show the kk (or ru) meaning, pick the English from 4 (the item's
  ready `*_to_en_wrong` pool), then say it aloud (no recording). The pick is marked. No audio playback in v1: word
  rows have no audio, and voice rendering is parked (owner, 30 Nov). Words without answer pools (not `quizzable`)
  are not added.

### The warm-up (one daily review)

`GET /v1/warmup` keeps its shape and adds two parts:

```json
{"items": [...fixes as now...], "due": 4,
 "words": [{"id": "…", "english": "vegetarian", "meaning_kk": "…", "meaning_ru": "…",
            "choices": ["vegetarian", "…", "…", "…"]}],
 "grammar": {"topic_id": "A2-MOD-02", "name_kk": "…", "name_ru": "…", "set_id": "…", "items": [...3 items...]}}
```

- Up to 3 fixes (as now), up to 5 due words, and one mini-set of 3 exercises on the learner's weakest topic
  (a `practising` topic with the lowest recent score, else the topic of the newest fix with a topic; none if neither).
- The grammar mini-set is once per Almaty day: the same `set_id` is returned until its results are posted, and none
  after that until the next day.
- The Today card shows when anything is waiting: fixes or words due, or today's mini-set not done. `due` counts all
  three (a mini-set counts as one).
- Word reviews post to `POST /v1/words/{id}/review` `{result: right|again}` (row lock, like fixes). The grammar
  mini-set posts results like any set.
- Warm-up never counts against the daily mission and needs no Plus.

### Прогресс

`GET /v1/progress` gains:

```json
"skills": {
  "grammar": {"level": "A2", "mastered": 4, "total": 36, "earlier_mastered": 3},
  "vocabulary": {"seen": 140, "used": 86, "known": 51}
}
```

- `grammar.total` = topics at the learner's **current level only**; `mastered` = those of them in `mastered` (owner,
  1 Dec: a reachable goal per level, nothing claimed that was not earned). The count starts again at each new level.
- `earlier_mastered` = topics below the current level that the learner mastered through practice; shown as a small
  line ("earlier levels: 3 mastered") only when it is above 0. Lower-level topics are never assumed known.
- `GET /v1/practice/grammar/topics` lists topics at the learner's level and below with name kk/ru, category and
  state, for the "practise a topic" screen (grouped by category, weakest first).

### App

- Report: each correction and next step with a topic shows «Жаттығу» next to the topic chip; it opens the
  practice set screen. After the set, a short result ("4 / 5 — ереже бекіп келеді") and back to the report.
- Practice set screen: one exercise at a time; a renderer per format (choice formats share one; `type_form` has a
  text field; `judge` is right/wrong; `find_mistake` taps a word or picks an option, as the item gives); instant
  feedback with the explanation, never red; results posted at the end (retry on network failure with the same
  `set_id`).
- Warm-up screen: the existing fix cards, then word cards, then the 3-exercise mini-set; skipping is allowed.
- Прогресс: two new rows (grammar, vocabulary) under speaking, and a «Тақырыпты жаттықтыру» entry that opens the
  topic list.
- kk/ru everywhere; content falls back to ru where kk is missing.

### Launch: existing learners (builder's call, check)

At launch, `learner_words` is filled from each learner's past reports (practise and flagged words), with first
reviews spread over the next 7 days so nobody opens a wall of due words. `topic_progress` starts empty: mastery
needs practice attempts, which did not exist before.

## As built (endpoints)

| Endpoint | What |
|---|---|
| `GET /v1/practice/grammar/{topic_id}` | 5 exercises on a topic (topic ≤ learner level + 1): `{set_id, topic, items}` |
| `POST /v1/practice/grammar/{set_id}/results` | `{answers: [{item_id, lang, answer}]}` → `{correct, total, topic: {id, state}}`; once per set |
| `GET /v1/practice/grammar/topics` | topics of the learner's level and below with `state` (new · practising · mastered) |
| `POST /v1/words/{id}/review` | `{result: right|again}` for a due word |
| `GET /v1/warmup` | adds `words[]` and `grammar` (today's mini-set or null); `due` counts all three |
| `GET /v1/progress` | adds `skills.grammar` and `skills.vocabulary` |

Each exercise has `mode`: `choice` (pick an option), `tap` (tap the word with the mistake; `tap: {index, start,
end}`) or `type` (write the form). `en`, `ru` and `kk` variants (`en`: the base exercise without the Russian help, see `docs/api-v1.md`,
"Interface language") carry `title`, `prompt`, `instruction`, `options`
(`text`, `correct`, `explanation`, `rule`), `accepted`, `explanation`, `rule`; `kk` is null unless the item is
`kk_ready`. Reminders keep counting fixes only: their text says «{n} түзету».

Launch: `uv run python -m scripts.practice backfill-words` once (safe to repeat).

## Constraints

- No AI calls; everything is marked from library data.
- Library rows can be retired or changed by the nightly sync: attempts keep the item id and topic id; a retired
  item is never served again but its attempts still count.
- Server marks are the truth for progress; the phone's marks are only for speed.
- All new endpoints: signed in, consent not required (no audio), per-user rate limits like other GETs/POSTs.
- Account deletion must erase `practice_attempts`, `topic_progress`, `learner_words` (add to the purge job).

## Left to the builder

- Exact table columns, indexes and migrations; how recent results are stored.
- Exercise selection details beyond the rules above (randomness, seeding).
- The exact kk/ru copy (to be reviewed by a native speaker, as with the rest of the app).
- Widget structure in the app, following the existing report and warm-up screens.
