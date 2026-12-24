"""Words of the public account-deletion page (`/legal/{lang}/delete-account`), in each language.

DRAFT until the lawyer approves it. What is deleted and kept must match `app/modules/account/purge.py`, and the
buttons in `<b>` must match the app's labels (uyren-mobile, `lib/l10n`). The texts are our own HTML, so they are
not escaped: never put anything a learner typed into them.
"""

from dataclasses import dataclass

from app.modules.legal.texts import CONTACT, Lang

APP_STEPS_ID, EMAIL_ID = "in-the-app", "by-email"
GOOGLE_PLAY_SUBSCRIPTIONS = "https://play.google.com/store/account/subscriptions"
APP_STORE_SUBSCRIPTIONS = "https://apps.apple.com/account/subscriptions"


@dataclass(frozen=True)
class PageText:
    language: str
    title: str
    intro: str
    subscription_title: str
    subscription: str
    app_title: str
    app_steps: tuple[str, ...]
    app_result: str
    email_title: str
    email_intro: str
    email_details: tuple[str, ...]
    email_button: str
    email_after: str
    email_subject: str
    email_opening: str
    deleted_title: str
    deleted: tuple[str, ...]
    deleted_when: str
    kept_title: str
    kept: tuple[str, ...]
    policy: str


_STORES = {
    "play": f'<a href="{GOOGLE_PLAY_SUBSCRIPTIONS}">Google Play</a>',
    "apple": f'<a href="{APP_STORE_SUBSCRIPTIONS}">App Store</a>',
}

PAGE_TEXTS: dict[Lang, PageText] = {
    "en": PageText(
        language="English",
        title="Delete your Uyren account",
        intro="You can delete your account and its data in the Uyren app, or without it as described below. "
        "Removing the app from your phone does not delete the account.",
        subscription_title="Paying for Plus? Cancel it first",
        subscription="Deleting the account does not cancel a store subscription, and the store will keep charging you. "
        f"Cancel it in {_STORES['play']} or the {_STORES['apple']}, wherever you bought it.",
        app_title="In the app",
        app_steps=(
            "Open Uyren and tap <b>Profile</b>, the last tab at the bottom.",
            "Scroll down and tap <b>Delete account</b>.",
            "Tick <b>I understand this cannot be undone.</b>",
            "Tap <b>Yes, delete</b>.",
        ),
        app_result="The account closes at once.",
        email_title="Without the app, by email",
        email_intro=f"Write to {CONTACT}. We do not store your email address, so tell us enough to find the account:",
        email_details=(
            "Your name in Uyren",
            "How you signed in (Google or Apple)",
            "Your year of birth",
            "Your English level in Uyren",
            "The month you started",
            "The day you last used Uyren",
        ),
        email_button="Write the email",
        email_after="Never send us a password. If the details fit more than one account, or we are not sure it is "
        "yours, we will write back with a question before deleting anything. We delete the account within 30 days of "
        "your request.",
        email_subject="Delete my Uyren account",
        email_opening="Please delete my Uyren account and its data.",
        deleted_title="What is deleted",
        deleted=(
            "Voice recordings and their text",
            "Texts you wrote, reports, scores and mistakes",
            "Your level, progress, saved words and practice",
            "Your name, picture, About you, goals, year of birth and consent",
            "The link to your Google or Apple account",
            "Plus access, reminders, the device token and feedback you sent",
        ),
        deleted_when="The erasing starts right after the account closes and finishes within 30 days. It cannot be "
        "undone.",
        kept_title="What is kept, and for how long",
        kept=(
            "<b>Kaspi payments.</b> The plan, amount, date and payment number stay as accounting records, for as long "
            "as accounting rules require. They carry the random account number, but no name or contact details.",
            "<b>A random account number</b> with the dates the account was opened and deleted. It has no end date and "
            "does not say who you are.",
            "<b>Backup copies.</b> Up to 30 days, then they are replaced.",
            "<b>Crash reports.</b> Up to 90 days in Firebase, under the random account number.",
            "<b>Usage statistics.</b> Up to 14 months in Google Analytics, under the random account number.",
            "<b>Store purchases.</b> Google and Apple keep their own records of what you bought from them.",
            "<b>Subscription records.</b> If you bought Plus in a store, RevenueCat, which handles subscriptions for us, "
            "keeps those purchases under the random account number, with no set end date.",
        ),
        policy="Privacy policy (PDF)",
    ),
    "kk": PageText(
        language="Қазақша",
        title="Uyren аккаунтын жою",
        intro="Аккаунтыңыз бен деректеріңізді Uyren қосымшасында немесе төменде жазылғандай қосымшасыз жоя "
        "аласыз. Қосымшаны телефоннан өшіру аккаунтты жоймайды.",
        subscription_title="Plus жазылымыңыз бар ма? Алдымен соны тоқтатыңыз",
        subscription="Аккаунтты жою дүкендегі жазылымды тоқтатпайды, дүкен ақы алуды жалғастыра береді. Оны қай "
        f"жерден сатып алсаңыз, сол жерде тоқтатыңыз: {_STORES['play']} немесе {_STORES['apple']}.",
        app_title="Қосымшада",
        app_steps=(
            "Uyren-ді ашып, төмендегі соңғы қойындыны — <b>Профиль</b> — басыңыз.",
            "Төмен айналдырып, <b>Аккаунтты жою</b> жолын басыңыз.",
            "<b>Мұны қайтару мүмкін емес екенін түсінемін.</b> дегенге белгі қойыңыз.",
            "<b>Иә, жою</b> түймесін басыңыз.",
        ),
        app_result="Аккаунт бірден жабылады.",
        email_title="Қосымшасыз, email арқылы",
        email_intro=f"{CONTACT} поштасына жазыңыз. Біз email мекенжайыңызды сақтамаймыз, сондықтан аккаунтты табу "
        "үшін мыналарды жазыңыз:",
        email_details=(
            "Uyren-дегі атыңыз",
            "Қалай кірдіңіз (Google немесе Apple)",
            "Туған жылыңыз",
            "Uyren-дегі ағылшын тілі деңгейіңіз",
            "Қай айда бастадыңыз",
            "Uyren-ді соңғы рет қай күні аштыңыз",
        ),
        email_button="Хат жазу",
        email_after="Құпиясөзіңізді ешқашан жібермеңіз. Мәлімет бірнеше аккаунтқа сәйкес келсе немесе аккаунт сіздікі "
        "екеніне сенімді болмасақ, ештеңені жоймай тұрып сізге сұрақ қойып жазамыз. Аккаунтты өтінішіңізден кейін 30 "
        "күн ішінде жоямыз.",
        email_subject="Uyren аккаунтымды жойыңыз",
        email_opening="Uyren аккаунтым мен деректерімді жоюыңызды сұраймын.",
        deleted_title="Не жойылады",
        deleted=(
            "Дауыс жазбалары және олардың мәтіні",
            "Жазған мәтіндеріңіз, есептер, бағалар және қателер",
            "Деңгейіңіз, прогресіңіз, сақталған сөздер мен жаттығулар",
            "Атыңыз, суретіңіз, «Өзім туралы» мәтініңіз, мақсаттарыңыз, туған жылыңыз және келісіміңіз",
            "Google немесе Apple аккаунтыңызбен байланыс",
            "Plus қолжетімділігі, еске салулар, құрылғы токені және жіберген пікірлеріңіз",
        ),
        deleted_when="Жою аккаунт жабылған бойда басталып, 30 күн ішінде аяқталады. Мұны қайтару мүмкін емес.",
        kept_title="Не сақталады және қанша уақыт",
        kept=(
            "<b>Kaspi төлемдері.</b> Тариф, сома, күні және төлем нөмірі бухгалтерлік жазба ретінде есеп ережелері "
            "талап еткен мерзімге дейін сақталады. Онда кездейсоқ аккаунт нөмірі бар, бірақ атыңыз да, байланыс деректеріңіз де жоқ.",
            "<b>Кездейсоқ аккаунт нөмірі</b> және аккаунт ашылған, жойылған күндер. Мерзімі шектелмеген, бірақ сіздің "
            "кім екеніңізді көрсетпейді.",
            "<b>Резервтік көшірмелер.</b> 30 күнге дейін, содан кейін жаңасымен ауыстырылады.",
            "<b>Қате туралы есептер.</b> Firebase-те 90 күнге дейін, кездейсоқ аккаунт нөмірімен.",
            "<b>Пайдалану статистикасы.</b> Google Analytics-те 14 айға дейін, кездейсоқ аккаунт нөмірімен.",
            "<b>Дүкендегі сатып алулар.</b> Google мен Apple өздерінен сатып алғаныңыз туралы жазбаны өздері сақтайды.",
            "<b>Жазылым жазбалары.</b> Plus-ті дүкеннен сатып алсаңыз, біз үшін жазылымдарды жүргізетін RevenueCat сол "
            "сатып алуларды кездейсоқ аккаунт нөмірімен, мерзімі белгіленбей сақтайды.",
        ),
        policy="Құпиялылық саясаты (PDF)",
    ),
    "ru": PageText(
        language="Русский",
        title="Удалить аккаунт Uyren",
        intro="Удалить аккаунт и данные можно в приложении Uyren или без него, как описано ниже. "
        "Если просто убрать приложение с телефона, аккаунт останется.",
        subscription_title="Есть подписка Plus? Сначала отмените её",
        subscription="Удаление аккаунта не отменяет подписку в магазине, и магазин продолжит списывать деньги. "
        f"Отмените её там, где покупали: в {_STORES['play']} или {_STORES['apple']}.",
        app_title="В приложении",
        app_steps=(
            "Откройте Uyren и нажмите <b>Профиль</b> — последнюю вкладку внизу.",
            "Прокрутите вниз и нажмите <b>Удалить аккаунт</b>.",
            "Отметьте <b>Я понимаю, что это нельзя отменить.</b>",
            "Нажмите <b>Да, удалить</b>.",
        ),
        app_result="Аккаунт закроется сразу.",
        email_title="Без приложения, по email",
        email_intro=f"Напишите на {CONTACT}. Мы не храним ваш email, поэтому укажите данные, по которым найдём аккаунт:",
        email_details=(
            "Ваше имя в Uyren",
            "Как вы входили (Google или Apple)",
            "Год рождения",
            "Ваш уровень английского в Uyren",
            "В каком месяце вы начали",
            "Когда вы последний раз открывали Uyren",
        ),
        email_button="Написать письмо",
        email_after="Никогда не присылайте пароль. Если данные подходят к нескольким аккаунтам или мы не уверены, что "
        "аккаунт ваш, мы сначала напишем вам с вопросом и ничего не удалим. Мы удаляем аккаунт в течение 30 дней после "
        "запроса.",
        email_subject="Удалите мой аккаунт Uyren",
        email_opening="Прошу удалить мой аккаунт Uyren и мои данные.",
        deleted_title="Что удаляется",
        deleted=(
            "Записи голоса и их текст",
            "Написанные вами тексты, отчёты, оценки и ошибки",
            "Ваш уровень, прогресс, сохранённые слова и упражнения",
            "Имя, картинка, текст «О себе», цели, год рождения и согласие",
            "Связь с вашим аккаунтом Google или Apple",
            "Доступ к Plus, напоминания, токен устройства и отправленные отзывы",
        ),
        deleted_when="Удаление начинается сразу после закрытия аккаунта и завершается в течение 30 дней. Отменить его "
        "нельзя.",
        kept_title="Что остаётся и на какой срок",
        kept=(
            "<b>Платежи через Kaspi.</b> Тариф, сумма, дата и номер платежа остаются как бухгалтерские записи на срок, "
            "которого требуют правила учёта. В них есть случайный номер аккаунта, но нет имени и контактов.",
            "<b>Случайный номер аккаунта</b> и даты, когда аккаунт открыли и удалили. Срок не ограничен, но по номеру "
            "нельзя узнать, кто вы.",
            "<b>Резервные копии.</b> До 30 дней, затем их заменяют новые.",
            "<b>Отчёты о сбоях.</b> До 90 дней в Firebase, под случайным номером аккаунта.",
            "<b>Статистика использования.</b> До 14 месяцев в Google Analytics, под случайным номером аккаунта.",
            "<b>Покупки в магазине.</b> Google и Apple сами хранят записи о том, что вы у них купили.",
            "<b>Записи о подписке.</b> Если вы купили Plus в магазине, RevenueCat, который ведёт для нас подписки, хранит "
            "эти покупки под случайным номером аккаунта, без установленного срока.",
        ),
        policy="Политика конфиденциальности (PDF)",
    ),
}
