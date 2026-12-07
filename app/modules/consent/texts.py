"""Consent texts, versioned in code so a change ships with a review.

DRAFT: the wording below is a placeholder until the lawyer approves it (see the architecture doc,
"Hosting, security and consent"). Changing it means adding a new version, never editing an old one.

v2 (2026-12): a parent or guardian confirms on the learner's device; v1 said "by SMS code".
"""

from dataclasses import dataclass


@dataclass(frozen=True)
class Processor:
    name: str
    purpose: dict[str, str]
    country: str


@dataclass(frozen=True)
class ConsentText:
    version: str
    title: dict[str, str]
    body_md: dict[str, str]
    processors: tuple[Processor, ...]


PROCESSORS = (
    Processor("Soniox", {"kk": "Сөзіңізді мәтінге айналдыру", "ru": "Распознавание речи"}, "US"),
    Processor(
        "Microsoft Azure",
        {"kk": "Айтылымды бағалау және Дана дауысы", "ru": "Оценка произношения и голос Даны"},
        "EU",
    ),
    Processor("Anthropic", {"kk": "Дананың жауабы және есеп", "ru": "Ответы Даны и отчёт"}, "US"),
)

CURRENT = ConsentText(
    version="2026-12-v2-draft",
    title={"kk": "Дауыс жазбаларына келісім", "ru": "Согласие на запись голоса"},
    body_md={
        "kk": (
            "Uyren сіздің дауысыңызды жазып, ағылшын тіліндегі сөйлеуіңізді бағалайды.\n\n"
            "Жазбалар мен деректер Қазақстандағы серверлерде 12 ай сақталады. Оларды кез келген уақытта өшіре аласыз.\n\n"
            "Әр жазба бағалау үшін төмендегі қызметтерге бір рет жіберіледі. Олар оны біз үшін сақтамайды.\n\n"
            "Жазбалар сіздің бөлек рұқсатыңызсыз модельдерді үйретуге пайдаланылмайды.\n\n"
            "18 жасқа толмаған болсаңыз, ата-анаңыз немесе қамқоршыңыз осы құрылғыда келісімін растауы керек."
        ),
        "ru": (
            "Uyren записывает ваш голос, чтобы оценить, как вы говорите по-английски.\n\n"
            "Записи и данные хранятся на серверах в Казахстане 12 месяцев. Вы можете удалить их в любой момент.\n\n"
            "Каждая запись один раз отправляется перечисленным ниже сервисам для оценки. Они не хранят её для нас.\n\n"
            "Записи не используются для обучения моделей без вашего отдельного согласия.\n\n"
            "Если вам нет 18 лет, родитель или опекун подтверждает согласие на этом устройстве."
        ),
    },
    processors=PROCESSORS,
)


def current_text() -> ConsentText:
    return CURRENT
