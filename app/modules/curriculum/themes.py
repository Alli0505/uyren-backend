"""Unit titles for tilmate themes, in the order a learner meets them (everyday first).

Kazakh and Russian wording is a draft for native-speaker review.
"""

MIXED = "Mixed"

THEMES: dict[str, tuple[str, str]] = {
    "Family & people": ("Отбасы және адамдар", "Семья и люди"),
    "Food & drink": ("Тағам мен сусын", "Еда и напитки"),
    "Home & furniture": ("Үй және жиһаз", "Дом и мебель"),
    "Hobbies & free time": ("Хобби және бос уақыт", "Хобби и свободное время"),
    "Town & places": ("Қала және орындар", "Город и места"),
    "Shopping & money": ("Сауда және ақша", "Покупки и деньги"),
    "Travel & transport": ("Саяхат және көлік", "Путешествия и транспорт"),
    "School & education": ("Мектеп және білім", "Школа и образование"),
    "Clothes": ("Киім", "Одежда"),
    "Weather & seasons": ("Ауа райы және жыл мезгілдері", "Погода и времена года"),
    "Time, dates & numbers": ("Уақыт, күн және сандар", "Время, даты и числа"),
    "Nature & animals": ("Табиғат және жануарлар", "Природа и животные"),
    "Sport": ("Спорт", "Спорт"),
    "Body & health": ("Дене және денсаулық", "Тело и здоровье"),
    "Media & entertainment": ("Медиа және ойын-сауық", "Медиа и развлечения"),
    "Technology & communication": ("Технология және байланыс", "Технологии и общение"),
    "Work & jobs": ("Жұмыс және мамандықтар", "Работа и профессии"),
    "Feelings & personality": ("Сезім және мінез", "Чувства и характер"),
    "General words": ("Жалпы тақырыптар", "Общие темы"),
    MIXED: ("Аралас тақырыптар", "Разные темы"),
}

THEME_ORDER = list(THEMES)


def titles(theme: str) -> tuple[str, str]:
    return THEMES.get(theme, (theme, theme))


def can_do(theme: str) -> tuple[str, str]:
    kk, ru = titles(theme)
    return f"«{kk}» тақырыбында ағылшынша сөйлей аласыз", f"Вы говорите по-английски на тему «{ru}»"


def can_do_en(theme: str) -> str:
    """Themes are named in English already (tilmate's own names), so the English title is the theme. A daily set
    is named after its clip, not a theme, and has no "can do" line."""
    return f"You can speak English about “{theme}”" if theme in THEMES else ""


def theme_rank(theme: str) -> tuple[int, str]:
    return (THEME_ORDER.index(theme), theme) if theme in THEMES else (len(THEME_ORDER), theme)
