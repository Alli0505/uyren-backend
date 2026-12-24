"""Consent texts, versioned in code so a change ships with a review.

DRAFT: the wording below is a placeholder until the lawyer approves it (see the architecture doc,
"Hosting, security and consent"). Changing it means adding a new version, never editing an old one.

v2 (2026-12): a parent or guardian confirms on the learner's device; v1 said "by SMS code". English added
(a translation of the same v2 text, so the version is the same in every language).
v3 (2026-12): data kept on servers in the EU (Railway, Netherlands), not Kazakhstan; Azure runs in the UK.
v4 (2026-12): says what is erased after 12 months (what the learner said and wrote) and what stays until the
account is deleted (level, scores, progress), as the retention job does (docs/retention-v1.md).
v5 (2026-12): the services are described without Dana, who is no longer in the app. The body is as in v4.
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
    Processor(
        "Soniox",
        {
            "en": "Turns your speech into text",
            "kk": "Сөзіңізді мәтінге айналдыру",
            "ru": "Распознавание речи",
        },
        "US",
    ),
    Processor(
        "Microsoft Azure",
        {
            "en": "Checks your pronunciation and makes the app's voice",
            "kk": "Айтылымды бағалау және қосымша дауысы",
            "ru": "Оценка произношения и голос приложения",
        },
        "UK",
    ),
    Processor(
        "Anthropic",
        {
            "en": "Writes your feedback and report",
            "kk": "Кері байланыс пен есеп жазу",
            "ru": "Обратная связь и отчёт",
        },
        "US",
    ),
)

CURRENT = ConsentText(
    version="2026-12-v5-draft",
    title={
        "en": "Consent to voice recording",
        "kk": "Дауыс жазбаларына келісім",
        "ru": "Согласие на запись голоса",
    },
    body_md={
        "en": (
            "Uyren records your voice to check how you speak English.\n\n"
            "Your voice recordings, what you say and write, and the comments on it are kept on servers in the European Union for 12 months, then erased. Your level, scores and progress stay until you delete your account. You can delete everything at any time.\n\n"
            "Each recording is sent one time to the services below to be checked. They do not keep it for us.\n\n"
            "Your recordings are not used to train AI models unless you say yes separately.\n\n"
            "If you are under 18, a parent or guardian must confirm on this device."
        ),
        "kk": (
            "Uyren сіздің дауысыңызды жазып, ағылшын тіліндегі сөйлеуіңізді бағалайды.\n\n"
            "Дауыс жазбаларыңыз, айтқаныңыз бен жазғаныңыз және оларға берілген түсініктемелер Еуропалық Одақтағы серверлерде 12 ай сақталып, содан кейін өшіріледі. Деңгейіңіз, ұпайларыңыз және прогресіңіз аккаунтыңызды өшіргенге дейін сақталады. Бәрін кез келген уақытта өшіре аласыз.\n\n"
            "Әр жазба бағалау үшін төмендегі қызметтерге бір рет жіберіледі. Олар оны біз үшін сақтамайды.\n\n"
            "Жазбалар сіздің бөлек рұқсатыңызсыз модельдерді үйретуге пайдаланылмайды.\n\n"
            "18 жасқа толмаған болсаңыз, ата-анаңыз немесе қамқоршыңыз осы құрылғыда келісімін растауы керек."
        ),
        "ru": (
            "Uyren записывает ваш голос, чтобы оценить, как вы говорите по-английски.\n\n"
            "Записи голоса, то, что вы говорите и пишете, и комментарии к этому хранятся на серверах в Европейском союзе 12 месяцев, затем удаляются. Уровень, баллы и прогресс хранятся, пока вы не удалите аккаунт. Вы можете удалить всё в любой момент.\n\n"
            "Каждая запись один раз отправляется перечисленным ниже сервисам для оценки. Они не хранят её для нас.\n\n"
            "Записи не используются для обучения моделей без вашего отдельного согласия.\n\n"
            "Если вам нет 18 лет, родитель или опекун подтверждает согласие на этом устройстве."
        ),
    },
    processors=PROCESSORS,
)

DEFAULT_LANG = "en"


def current_text() -> ConsentText:
    return CURRENT
