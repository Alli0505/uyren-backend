"""The main parts of grammar that topics are listed under (docs/practice-v1.md, "Topic groups").

tilmate gives every grammar topic a `category`; that is the grouping. This module adds what tilmate does not
have: a stable id, the teaching order, and Kazakh and Russian titles (drafts for native-speaker review, like
the app's other copy). A category tilmate adds later still gets a group of its own, titled in English, until
it is named here; a topic with no category goes to «Other».
"""

import re
from dataclasses import dataclass


@dataclass(frozen=True)
class Group:
    id: str
    title_en: str  # tilmate's `category`, word for word
    title_kk: str
    title_ru: str


OTHER = Group("other", "Other", "Басқа", "Другое")
# In the order the screen shows them.
GROUPS: tuple[Group, ...] = (
    Group("verbs-tenses", "Verbs & tenses", "Етістіктер мен шақтар", "Глаголы и времена"),
    Group("modal-verbs", "Modal verbs", "Модаль етістіктер", "Модальные глаголы"),
    Group(
        "nouns-determiners", "Nouns & determiners", "Зат есімдер мен артикльдер", "Существительные и артикли"
    ),
    Group("pronouns", "Pronouns", "Есімдіктер", "Местоимения"),
    Group(
        "adjectives-adverbs", "Adjectives & adverbs", "Сын есімдер мен үстеулер", "Прилагательные и наречия"
    ),
    Group("prepositions", "Prepositions", "Предлогтар", "Предлоги"),
    Group(
        "questions-word-order", "Questions & word order", "Сұрақтар мен сөз тәртібі", "Вопросы и порядок слов"
    ),
    Group("infinitive-ing", "Infinitive & -ing", "Инфинитив және -ing", "Инфинитив и -ing"),
    Group("passive-causative", "Passive & causative", "Ырықсыз етіс және каузатив", "Пассив и каузатив"),
    Group(
        "clauses-conditionals",
        "Clauses & conditionals",
        "Бағыныңқы және шартты сөйлемдер",
        "Придаточные и условные предложения",
    ),
    Group("reported-speech", "Reported speech", "Төлеу сөз", "Косвенная речь"),
    Group("linking-words", "Linking words", "Байланыстырушы сөздер", "Слова-связки"),
    OTHER,
)
_NOT_ID = re.compile(r"[^a-z0-9]+")


def _key(category: str) -> str:
    return _NOT_ID.sub("-", category.lower()).strip("-")


_BY_KEY = {_key(group.title_en): group for group in GROUPS}
_ORDER = {group.id: position for position, group in enumerate(GROUPS)}


def group_for(category: str | None) -> Group:
    """The one group a topic with this tilmate category belongs to."""
    name = " ".join((category or "").split())
    key = _key(name)
    if not key:
        return OTHER
    return _BY_KEY.get(key) or Group(key[:48], name, name, name)


def sort_key(group: Group) -> tuple[int, str]:
    """Named parts in their order, then parts not named yet (by title), then «Other»."""
    if group.id == OTHER.id:
        return (len(GROUPS) + 1, "")
    return (_ORDER.get(group.id, len(GROUPS)), group.title_en.lower())
