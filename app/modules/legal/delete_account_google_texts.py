"""Words for deleting an account by signing in with Google on the public page, in each language.

DRAFT until the lawyer approves it. Our own HTML, not escaped (see `delete_account_texts.py`).
"""

from dataclasses import dataclass

from app.modules.legal.texts import CONTACT, Lang


@dataclass(frozen=True)
class Message:
    title: str
    body: str


@dataclass(frozen=True)
class GoogleText:
    title: str
    intro: str
    button: str
    confirm_title: str
    account: str
    confirm_body: str
    confirm_button: str
    other_account: str
    cancel: str
    retry: str
    back: str
    done: Message
    not_found: Message
    failed: Message
    too_many: Message


GOOGLE_TEXTS: dict[Lang, GoogleText] = {
    "en": GoogleText(
        title="Without the app, with Google",
        intro="If you sign in to Uyren with Google, choose the same Google account here. We will show you the "
        "account and ask before deleting it. Google does not send us your name or email.",
        button="Sign in with Google",
        confirm_title="Delete this account?",
        account="Name in Uyren",
        confirm_body="The account closes at once and its data is erased within 30 days. You cannot undo this. "
        "Deleting it does not cancel a store subscription.",
        confirm_button="Yes, delete",
        other_account="Choose another Google account",
        cancel="Cancel",
        retry="Try again",
        back="About deleting an account",
        done=Message(
            "Your account is deleted", "It is closed now, and its data will be erased within 30 days."
        ),
        not_found=Message(
            "No Uyren account found",
            "This Google account has no Uyren account, or it is already deleted. Try another Google account. If you "
            f"signed in with Apple, write to {CONTACT}.",
        ),
        failed=Message(
            "That did not work", "Nothing was deleted. The sign-in may have taken too long. Please try again."
        ),
        too_many=Message("Too many tries", "Nothing was deleted. Please try again in an hour."),
    ),
    "kk": GoogleText(
        title="Қосымшасыз, Google арқылы",
        intro="Uyren-ге Google арқылы кірсеңіз, осында сол Google аккаунтын таңдаңыз. Аккаунтты көрсетіп, жоймас бұрын "
        "сізден сұраймыз. Google бізге атыңызды да, email-іңізді де жібермейді.",
        button="Google арқылы кіру",
        confirm_title="Осы аккаунтты жоясыз ба?",
        account="Uyren-дегі аты",
        confirm_body="Аккаунт бірден жабылады, ал деректері 30 күн ішінде өшіріледі. Мұны қайтару мүмкін емес. "
        "Аккаунтты жою дүкендегі жазылымды тоқтатпайды.",
        confirm_button="Иә, жою",
        other_account="Басқа Google аккаунтын таңдау",
        cancel="Болдырмау",
        retry="Қайталап көру",
        back="Аккаунтты жою туралы",
        done=Message("Аккаунтыңыз жойылды", "Ол қазір жабылды, деректері 30 күн ішінде өшіріледі."),
        not_found=Message(
            "Uyren аккаунты табылмады",
            "Бұл Google аккаунтымен ашылған Uyren аккаунты жоқ немесе ол жойылған. Басқа Google аккаунтын таңдап "
            f"көріңіз. Apple арқылы кірген болсаңыз, {CONTACT} поштасына жазыңыз.",
        ),
        failed=Message(
            "Мұны орындау мүмкін болмады",
            "Ештеңе жойылған жоқ. Кіру тым ұзаққа созылған болуы мүмкін. Қайта көріңіз.",
        ),
        too_many=Message("Тым көп әрекет", "Ештеңе жойылған жоқ. Бір сағаттан кейін қайта көріңіз."),
    ),
    "ru": GoogleText(
        title="Без приложения, через Google",
        intro="Если вы входите в Uyren через Google, выберите здесь тот же аккаунт Google. Мы покажем найденный аккаунт "
        "и спросим вас перед удалением. Google не передаёт нам ваше имя и email.",
        button="Войти через Google",
        confirm_title="Удалить этот аккаунт?",
        account="Имя в Uyren",
        confirm_body="Аккаунт закроется сразу, а данные будут стёрты в течение 30 дней. Это нельзя отменить. "
        "Удаление не отменяет подписку в магазине.",
        confirm_button="Да, удалить",
        other_account="Выбрать другой аккаунт Google",
        cancel="Отмена",
        retry="Попробовать снова",
        back="Об удалении аккаунта",
        done=Message("Аккаунт удалён", "Он уже закрыт, а данные будут стёрты в течение 30 дней."),
        not_found=Message(
            "Аккаунт Uyren не найден",
            "С этим аккаунтом Google нет аккаунта Uyren, или он уже удалён. Попробуйте другой аккаунт Google. Если вы "
            f"входили через Apple, напишите на {CONTACT}.",
        ),
        failed=Message(
            "Не получилось",
            "Ничего не удалено. Возможно, вход занял слишком много времени. Попробуйте ещё раз.",
        ),
        too_many=Message("Слишком много попыток", "Ничего не удалено. Попробуйте снова через час."),
    ),
}
