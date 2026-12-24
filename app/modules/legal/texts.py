"""Temporary privacy policy and terms of use, the source of the PDFs in `pdfs/`.

DRAFT until the lawyer approves it. After a change, rebuild the PDFs: `uv run python -m scripts.legal_pdfs`.
Each document is a list of (heading, paragraphs); the first entry has no heading (the introduction).
"""

from typing import Literal

Lang = Literal["en", "kk", "ru"]
Page = Literal["privacy", "terms"]

LANGS: tuple[Lang, ...] = ("en", "kk", "ru")
PAGES: tuple[Page, ...] = ("privacy", "terms")

CONTACT = "hello@uyren.kz"
UPDATED: dict[Page, dict[Lang, str]] = {
    "privacy": {"en": "24 December 2026", "kk": "2026 жылғы 24 желтоқсан", "ru": "24 декабря 2026 г."},
    "terms": {"en": "21 December 2026", "kk": "2026 жылғы 21 желтоқсан", "ru": "21 декабря 2026 г."},
}

Section = tuple[str, tuple[str, ...]]

TITLES: dict[Page, dict[Lang, str]] = {
    "privacy": {"en": "Privacy policy", "kk": "Құпиялылық саясаты", "ru": "Политика конфиденциальности"},
    "terms": {"en": "Terms of use", "kk": "Пайдалану шарттары", "ru": "Условия использования"},
}

UPDATED_LABEL = {"en": "Last updated", "kk": "Соңғы өзгеріс", "ru": "Последнее изменение"}
DRAFT_NOTE = {
    "en": "Temporary version. A full version will replace it.",
    "kk": "Уақытша нұсқа. Кейін толық нұсқамен ауыстырылады.",
    "ru": "Временная версия. Позже её заменит полная.",
}

PRIVACY: dict[Lang, tuple[Section, ...]] = {
    "en": (
        (
            "",
            (
                "Uyren is an app for learning to speak English. This policy explains what data we collect, why, "
                "where it is kept and what you can do about it.",
            ),
        ),
        (
            "1. What we collect",
            (
                "Your Apple or Google account ID, depending on how you sign in. We do not ask Apple for your name or "
                "email, and we never get your Apple or Google password.",
                "If you sign in with Apple: an encrypted key from Apple. We use it only to end Uyren's access to your Apple "
                "account when you delete your Uyren account.",
                "If you sign in with Google: a one-way code made from your email address. We do not keep the address "
                "itself. The code lets us recognise you if we have given your address free access.",
                "Google also sends us your name and picture with the sign-in. We do not use or keep them.",
                "What you tell us: your name, goals, year of birth and consent, what you write under About you (you can leave "
                "it empty), and the feedback you send us.",
                "Your learning: voice recordings of your answers, their text, the texts you write, your reports, "
                "level and progress.",
                "Technical data: crash reports and how the app is used (Firebase Crashlytics and Analytics), your approximate "
                "location, such as your city, which Google Analytics works out from your IP address, and a device token if "
                "you turn on reminders. We do not ask for your exact location.",
                "If you subscribe: your plan, its status and dates, which we get through RevenueCat. Payments are made "
                "through the App Store or Google Play; we never see your card.",
            ),
        ),
        (
            "2. Why we use it",
            (
                "To run your lessons, check your speaking and writing, keep your progress, send reminders you "
                "asked for, fix errors in the app and see how it is used so that we can improve it. We do not sell your data and do not show ads.",
            ),
        ),
        (
            "3. Where it is kept",
            (
                "Your data is kept on servers in the European Union (Railway, Netherlands).",
                "To check an answer, each recording or text is sent once to these services: Soniox (USA) turns "
                "speech into text; Microsoft Azure (UK) checks pronunciation and makes the app's voice; Anthropic "
                "(USA) writes your feedback and report. They do not keep it for us.",
                "Two more services get data under your random account number, never your recordings or texts: Google (USA) "
                "gets the crash reports, usage statistics and approximate location through Firebase, and RevenueCat (USA) "
                "gets your subscription purchases if you subscribe.",
                "Your recordings are not used to train AI models unless you say yes separately.",
            ),
        ),
        (
            "4. How long",
            (
                "For 12 months we keep what you say and write: your voice recordings and their text, the texts you "
                "write, your listening and reading answers, your saved mistakes, the comments in your "
                "reports and the feedback you send us. Then it is erased automatically; this finishes within 30 days.",
                "Your account, profile, level, scores, lesson dates, progress and word list stay until you delete your "
                "account, so that you do not lose your progress. Your consent, reminder settings and subscription "
                "status stay as long.",
                "Google keeps crash reports for up to 90 days and usage statistics for up to 14 months. RevenueCat keeps "
                "subscription purchases with no set end date.",
                "You do not have to wait: in the app, Profile → Delete account erases your data; this finishes within "
                "30 days. The account deletion page lists the few records that stay and for how long.",
            ),
        ),
        (
            "5. Age",
            (
                "Uyren is for learners aged 14 and over. If you are under 18, a parent or guardian must confirm "
                "the consent on your device.",
            ),
        ),
        (
            "6. Your rights",
            (
                "You can see, correct and delete your data, and withdraw your consent at any time. For anything "
                f"else, write to {CONTACT}.",
            ),
        ),
        (
            "7. Changes",
            (
                "If we change this policy, we will publish the new version here and change the date at the top.",
            ),
        ),
    ),
    "kk": (
        (
            "",
            (
                "Uyren — ағылшын тілінде сөйлеуді үйренуге арналған қосымша. Бұл саясат біз қандай деректер "
                "жинайтынымызды, не үшін, қайда сақтайтынымызды және сіз не істей алатыныңызды түсіндіреді.",
            ),
        ),
        (
            "1. Не жинаймыз",
            (
                "Қалай кіргеніңізге қарай Apple немесе Google аккаунтыңыздың идентификаторы. Apple-дан атыңызды не "
                "email-іңізді сұрамаймыз, Apple не Google құпиясөзіңізді ешқашан алмаймыз.",
                "Apple арқылы кірсеңіз: Apple берген шифрланған кілт. Оны тек Uyren аккаунтын жойғаныңызда Uyren-нің Apple "
                "аккаунтыңызға қолжетімділігін тоқтату үшін пайдаланамыз.",
                "Google арқылы кірсеңіз: email мекенжайыңыздан жасалған біржақты код. Мекенжайдың өзін сақтамаймыз. "
                "Мекенжайыңызға тегін қолжетімділік берген болсақ, код сізді тануға көмектеседі.",
                "Google кіру кезінде атыңыз бен суретіңізді де жібереді. Біз оларды пайдаланбаймыз және сақтамаймыз.",
                "Өзіңіз айтқан мәлімет: атыңыз, мақсаттарыңыз, туған жылыңыз және келісіміңіз, «Өзім туралы» бөліміне "
                "жазғаныңыз (бос қалдыруға болады) және бізге жіберген пікірлеріңіз.",
                "Оқуыңыз: жауаптарыңыздың дауыс жазбалары, олардың мәтіні, жазған мәтіндеріңіз, есептеріңіз, "
                "деңгейіңіз бен прогресіңіз.",
                "Техникалық деректер: қате туралы есептер және қосымшаны пайдалану статистикасы (Firebase "
                "Crashlytics және Analytics), Google Analytics IP мекенжайыңыз бойынша анықтайтын шамамен алынған "
                "орналасқан жеріңіз (мысалы, қала), еске салуларды қоссаңыз — құрылғы токені. Нақты орналасқан "
                "жеріңізді сұрамаймыз.",
                "Жазылсаңыз: тарифіңіз, оның күйі мен мерзімдері; бұл деректерді RevenueCat арқылы аламыз. Төлем App "
                "Store немесе Google Play арқылы өтеді; картаңызды көрмейміз.",
            ),
        ),
        (
            "2. Не үшін қолданамыз",
            (
                "Сабақтарыңызды өткізу, сөйлеуіңіз бен жазуыңызды тексеру, прогресіңізді сақтау, сіз сұраған "
                "еске салуларды жіберу, қосымшадағы қателерді түзету және оны жақсарту үшін қалай пайдаланылатынын "
                "көру үшін. Деректеріңізді сатпаймыз және жарнама көрсетпейміз.",
            ),
        ),
        (
            "3. Қайда сақталады",
            (
                "Деректеріңіз Еуропалық Одақтағы серверлерде (Railway, Нидерланды) сақталады.",
                "Жауапты тексеру үшін әр жазба немесе мәтін төмендегі қызметтерге бір рет жіберіледі: Soniox "
                "(АҚШ) — сөзді мәтінге айналдырады; Microsoft Azure (Ұлыбритания) — айтылымды бағалайды және "
                "қосымша дауысын жасайды; Anthropic (АҚШ) — кері байланыс пен есеп жазады. Олар оны біз үшін "
                "сақтамайды.",
                "Тағы екі қызмет деректерді кездейсоқ аккаунт нөміріңізбен алады, бірақ жазбаларыңыз бен мәтіндеріңізді "
                "алмайды: Google (АҚШ) Firebase арқылы қате туралы есептерді, пайдалану статистикасын және шамамен "
                "алынған орналасқан жеріңізді алады; RevenueCat (АҚШ) жазылсаңыз, жазылым сатып алуларыңызды алады.",
                "Жазбалар сіздің бөлек рұқсатыңызсыз модельдерді үйретуге пайдаланылмайды.",
            ),
        ),
        (
            "4. Қанша уақыт",
            (
                "Айтқаныңыз бен жазғаныңызды 12 ай сақтаймыз: дауыс жазбалары және олардың мәтіні, жазған "
                "мәтіндеріңіз, тыңдалым мен оқылым жаттығуларындағы жауаптарыңыз, сақталған қателеріңіз, "
                "есептеріңіздегі түсініктемелер және бізге жіберген пікірлеріңіз. Содан кейін олар автоматты түрде "
                "өшіріледі; бұл 30 күн ішінде аяқталады.",
                "Прогресіңіз жоғалмауы үшін аккаунтыңыз, профиліңіз, деңгейіңіз, ұпайларыңыз, сабақ күндері, "
                "прогресіңіз және сөздер тізіміңіз аккаунтты өшіргеніңізге дейін сақталады. Келісіміңіз, еске салу "
                "баптаулары және жазылым күйі де сонша уақыт сақталады.",
                "Google қате туралы есептерді 90 күнге дейін, пайдалану статистикасын 14 айға дейін сақтайды. RevenueCat "
                "жазылым сатып алуларын мерзімі белгіленбей сақтайды.",
                "Күтудің қажеті жоқ: қосымшада Профиль → Аккаунтты жою деректеріңізді өшіреді; бұл 30 күн ішінде "
                "аяқталады. Қандай жазбалар қалатыны және қанша уақыт сақталатыны аккаунтты жою бетінде жазылған.",
            ),
        ),
        (
            "5. Жас",
            (
                "Uyren 14 жастан асқан оқушыларға арналған. 18 жасқа толмаған болсаңыз, ата-анаңыз немесе "
                "қамқоршыңыз келісімді сіздің құрылғыңызда растауы керек.",
            ),
        ),
        (
            "6. Құқықтарыңыз",
            (
                "Деректеріңізді көруге, түзетуге және өшіруге, келісіміңізді кез келген уақытта қайтарып алуға "
                f"болады. Басқа сұрақтар бойынша {CONTACT} поштасына жазыңыз.",
            ),
        ),
        (
            "7. Өзгерістер",
            ("Саясатты өзгертсек, жаңа нұсқасын осында жариялап, жоғарыдағы күнін жаңартамыз.",),
        ),
    ),
    "ru": (
        (
            "",
            (
                "Uyren — приложение для того, чтобы научиться говорить по-английски. Эта политика объясняет, какие "
                "данные мы собираем, зачем, где храним и что вы можете с ними сделать.",
            ),
        ),
        (
            "1. Что мы собираем",
            (
                "Идентификатор вашего аккаунта Apple или Google — в зависимости от способа входа. Имя и email у Apple "
                "мы не запрашиваем, пароли от Apple и Google не получаем.",
                "Если вы входите через Apple: зашифрованный ключ от Apple. Он нужен только для того, чтобы закрыть Uyren "
                "доступ к вашему аккаунту Apple, когда вы удаляете аккаунт Uyren.",
                "Если вы входите через Google: односторонний код, полученный из вашего email. Сам адрес мы не храним. "
                "Код позволяет узнать вас, если мы дали вашему адресу бесплатный доступ.",
                "При входе Google также передаёт ваше имя и фото. Мы их не используем и не храним.",
                "Что вы сообщаете сами: имя, цели, год рождения и согласие, то, что вы написали в поле «О себе» (его можно "
                "не заполнять), и отзывы, которые вы нам отправляете.",
                "Ваше обучение: записи голоса с ответами, их текст, написанные вами тексты, отчёты, уровень и "
                "прогресс.",
                "Технические данные: отчёты о сбоях и статистика использования (Firebase Crashlytics и Analytics), примерное "
                "местоположение, например город, которое Google Analytics определяет по IP-адресу, и токен устройства, "
                "если вы включили напоминания. Точное местоположение мы не запрашиваем.",
                "Если вы оформили подписку: тариф, её статус и сроки, которые мы получаем через RevenueCat. Оплата "
                "проходит через App Store или Google Play; данные карты мы не видим.",
            ),
        ),
        (
            "2. Зачем мы их используем",
            (
                "Чтобы проводить уроки, проверять вашу речь и письмо, сохранять прогресс, присылать напоминания, "
                "которые вы включили, исправлять ошибки в приложении и видеть, как им пользуются, чтобы его улучшать. "
                "Мы не продаём данные и не показываем рекламу.",
            ),
        ),
        (
            "3. Где они хранятся",
            (
                "Ваши данные хранятся на серверах в Европейском союзе (Railway, Нидерланды).",
                "Для проверки ответа каждая запись или текст один раз отправляется этим сервисам: Soniox (США) "
                "распознаёт речь; Microsoft Azure (Великобритания) оценивает произношение и озвучивает "
                "приложение; Anthropic (США) пишет обратную связь и отчёт. Они не хранят их для нас.",
                "Ещё два сервиса получают данные под случайным номером вашего аккаунта, но не записи и не тексты: Google "
                "(США) через Firebase получает отчёты о сбоях, статистику использования и примерное местоположение, а "
                "RevenueCat (США) — покупки подписки, если вы её оформили.",
                "Записи не используются для обучения моделей без вашего отдельного согласия.",
            ),
        ),
        (
            "4. Как долго",
            (
                "12 месяцев мы храним то, что вы говорите и пишете: записи голоса и их текст, написанные вами тексты, "
                "ваши ответы в заданиях на аудирование и чтение, сохранённые ошибки, комментарии в отчётах и отзывы, "
                "которые вы нам отправили. Затем они удаляются автоматически; это завершается в течение 30 дней.",
                "Аккаунт, профиль, уровень, баллы, даты занятий, прогресс и список слов хранятся, пока вы не удалите "
                "аккаунт, чтобы ваш прогресс не потерялся. Столько же хранятся ваше согласие, настройки напоминаний и "
                "статус подписки.",
                "Google хранит отчёты о сбоях до 90 дней, а статистику использования до 14 месяцев. RevenueCat хранит "
                "покупки подписки без установленного срока.",
                "Ждать не обязательно: в приложении Профиль → Удалить аккаунт стирает ваши данные; это завершается в "
                "течение 30 дней. Какие записи остаются и на какой срок, указано на странице удаления аккаунта.",
            ),
        ),
        (
            "5. Возраст",
            (
                "Uyren предназначен для учащихся от 14 лет. Если вам нет 18 лет, родитель или опекун подтверждает "
                "согласие на вашем устройстве.",
            ),
        ),
        (
            "6. Ваши права",
            (
                "Вы можете просмотреть, исправить и удалить свои данные и в любой момент отозвать согласие. По "
                f"другим вопросам пишите на {CONTACT}.",
            ),
        ),
        (
            "7. Изменения",
            ("Если мы изменим политику, мы опубликуем здесь новую версию и обновим дату вверху.",),
        ),
    ),
}

TERMS: dict[Lang, tuple[Section, ...]] = {
    "en": (
        (
            "",
            (
                "These terms apply when you use the Uyren app. By continuing, you agree to them and to the "
                "privacy policy.",
            ),
        ),
        (
            "1. Your account",
            (
                "You sign in with Apple or Google. The account is for one person; keep your device and that account "
                "safe. "
                "Uyren is for learners aged 14 and over; under 18, a parent or guardian must agree too.",
            ),
        ),
        (
            "2. The service",
            (
                "Uyren gives lessons and feedback on your English. The feedback is made with the help of AI and "
                "can be wrong; it is for learning, not an official certificate or exam result.",
            ),
        ),
        (
            "3. Fair use",
            (
                "Do not misuse the app: no attempts to break or overload it, no other people's voices or texts "
                "without their permission, nothing illegal or offensive in your answers.",
            ),
        ),
        (
            "4. Subscriptions",
            (
                "Some lessons need a paid subscription. It is bought through the App Store or Google Play, renews "
                "automatically until you cancel it in your store account, and refunds follow the store's rules.",
            ),
        ),
        (
            "5. Your content",
            (
                "Your recordings and texts stay yours. You allow us to process them only to run the service, as the "
                "privacy policy describes.",
            ),
        ),
        (
            "6. Availability and liability",
            (
                "We work to keep Uyren running but provide it as is, without a promise that it is always available "
                "or error-free. As far as the law allows, we are not liable for indirect losses from using it.",
            ),
        ),
        (
            "7. Ending",
            (
                "You can stop at any time and delete your account in Profile. We may close an account that breaks "
                "these terms.",
            ),
        ),
        (
            "8. Law and contact",
            (
                "These terms are governed by the law of the Republic of Kazakhstan. If we change them, we will "
                f"show the new version in the app. Questions: {CONTACT}.",
            ),
        ),
    ),
    "kk": (
        (
            "",
            (
                "Бұл шарттар Uyren қосымшасын пайдаланғанда қолданылады. Жалғастыру арқылы сіз осы шарттармен "
                "және құпиялылық саясатымен келісесіз.",
            ),
        ),
        (
            "1. Аккаунтыңыз",
            (
                "Apple немесе Google арқылы кіресіз. Аккаунт бір адамға арналған; құрылғыңыз бен сол аккаунтты "
                "қорғаңыз. "
                "Uyren 14 жастан асқан оқушыларға арналған; 18 жасқа дейін ата-ана немесе қамқоршы да келісуі керек.",
            ),
        ),
        (
            "2. Қызмет",
            (
                "Uyren ағылшын тілі бойынша сабақтар мен кері байланыс береді. Кері байланыс жасанды интеллект "
                "көмегімен жасалады және қате болуы мүмкін; ол оқуға арналған, ресми сертификат немесе емтихан "
                "нәтижесі емес.",
            ),
        ),
        (
            "3. Адал пайдалану",
            (
                "Қосымшаны теріс пайдаланбаңыз: оны бұзуға немесе шамадан тыс жүктеуге тырыспаңыз, басқалардың "
                "дауысы мен мәтінін рұқсатсыз жүктемеңіз, жауаптарыңызда заңсыз немесе қорлайтын нәрсе болмасын.",
            ),
        ),
        (
            "4. Жазылым",
            (
                "Кейбір сабақтар ақылы жазылымды қажет етеді. Ол App Store немесе Google Play арқылы сатып "
                "алынады, дүкендегі аккаунтыңызда тоқтатқанша автоматты түрде жаңарады, ақшаны қайтару дүкен "
                "ережелері бойынша жүреді.",
            ),
        ),
        (
            "5. Сіздің контентіңіз",
            (
                "Жазбаларыңыз бен мәтіндеріңіз сіздікі болып қалады. Сіз оларды тек қызметті ұсыну үшін, "
                "құпиялылық саясатында сипатталғандай өңдеуге рұқсат бересіз.",
            ),
        ),
        (
            "6. Қолжетімділік және жауапкершілік",
            (
                "Uyren жұмысын қамтамасыз етуге тырысамыз, бірақ оны «сол күйінде» ұсынамыз және әрқашан "
                "қолжетімді не қатесіз болатынына кепілдік бермейміз. Заң рұқсат ететін шекте оны пайдаланудан "
                "болған жанама шығындарға жауап бермейміз.",
            ),
        ),
        (
            "7. Тоқтату",
            (
                "Кез келген уақытта тоқтап, Профильде аккаунтыңызды өшіре аласыз. Осы шарттарды бұзған аккаунтты "
                "жабуымыз мүмкін.",
            ),
        ),
        (
            "8. Заң және байланыс",
            (
                "Бұл шарттар Қазақстан Республикасының заңнамасымен реттеледі. Оларды өзгертсек, жаңа нұсқасын "
                f"қосымшада көрсетеміз. Сұрақтар: {CONTACT}.",
            ),
        ),
    ),
    "ru": (
        (
            "",
            (
                "Эти условия действуют, когда вы пользуетесь приложением Uyren. Продолжая, вы соглашаетесь с ними и "
                "с политикой конфиденциальности.",
            ),
        ),
        (
            "1. Ваш аккаунт",
            (
                "Вы входите через Apple или Google. Аккаунт предназначен для одного человека; берегите своё устройство "
                "и этот аккаунт. Uyren — для учащихся от 14 лет; до 18 лет согласие даёт и родитель или опекун.",
            ),
        ),
        (
            "2. Сервис",
            (
                "Uyren даёт уроки и обратную связь по английскому. Обратная связь создаётся с помощью ИИ и может "
                "ошибаться; она для обучения, а не официальный сертификат или результат экзамена.",
            ),
        ),
        (
            "3. Честное использование",
            (
                "Не злоупотребляйте приложением: не пытайтесь его взломать или перегрузить, не загружайте чужой "
                "голос и тексты без разрешения, не отправляйте в ответах ничего незаконного или оскорбительного.",
            ),
        ),
        (
            "4. Подписка",
            (
                "Часть уроков доступна по платной подписке. Она покупается через App Store или Google Play, "
                "продлевается автоматически, пока вы не отмените её в аккаунте магазина, а возврат денег идёт по "
                "правилам магазина.",
            ),
        ),
        (
            "5. Ваш контент",
            (
                "Ваши записи и тексты остаются вашими. Вы разрешаете нам обрабатывать их только для работы "
                "сервиса, как описано в политике конфиденциальности.",
            ),
        ),
        (
            "6. Доступность и ответственность",
            (
                "Мы стараемся, чтобы Uyren работал, но предоставляем его «как есть», без обещания, что он всегда "
                "доступен и без ошибок. В пределах, допустимых законом, мы не отвечаем за косвенные убытки от его "
                "использования.",
            ),
        ),
        (
            "7. Прекращение",
            (
                "Вы можете остановиться в любой момент и удалить аккаунт в Профиле. Мы можем закрыть аккаунт, "
                "который нарушает эти условия.",
            ),
        ),
        (
            "8. Право и контакты",
            (
                "Эти условия регулируются законодательством Республики Казахстан. Если мы их изменим, мы покажем "
                f"новую версию в приложении. Вопросы: {CONTACT}.",
            ),
        ),
    ),
}

DOCUMENTS: dict[Page, dict[Lang, tuple[Section, ...]]] = {"privacy": PRIVACY, "terms": TERMS}
