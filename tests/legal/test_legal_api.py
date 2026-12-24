import pytest

from app.modules.consent.texts import current_text
from app.modules.legal.delete_account_texts import PAGE_TEXTS
from app.modules.legal.texts import CONTACT, DOCUMENTS, LANGS, PAGES, TITLES


@pytest.mark.parametrize("lang", ["en", "kk", "ru"])
@pytest.mark.parametrize("page", ["privacy", "terms"])
async def test_each_page_is_a_pdf_in_each_language(client, page, lang):
    response = await client.get(f"/legal/{lang}/{page}.pdf")

    assert response.status_code == 200
    assert response.headers["content-type"] == "application/pdf"
    assert response.content.startswith(b"%PDF")
    # Opened in the phone's viewer, not saved as a download.
    assert response.headers["content-disposition"].startswith("inline")


async def test_no_sign_in_is_needed(client):
    # The links sit on Welcome, before anyone signs in, and the stores open them too.
    assert (await client.get("/legal/kk/privacy.pdf")).status_code == 200


@pytest.mark.parametrize("path", ["/legal/de/privacy.pdf", "/legal/kk/cookies.pdf", "/legal/kk/privacy"])
async def test_unknown_language_or_page_is_not_found(client, path):
    assert (await client.get(path)).status_code in (404, 422)


def test_every_document_has_every_language_and_a_contact():
    for page in PAGES:
        assert set(TITLES[page]) == set(LANGS)
        for lang in LANGS:
            text = " ".join(p for _, paragraphs in DOCUMENTS[page][lang] for p in paragraphs)
            assert CONTACT in text


@pytest.mark.parametrize("lang", ["en", "kk", "ru"])
def test_the_policy_says_the_data_is_in_the_eu_not_kazakhstan(lang):
    where = {"en": "European Union", "kk": "Еуропалық Одақ", "ru": "Европейском союзе"}[lang]
    text = " ".join(p for _, paragraphs in DOCUMENTS["privacy"][lang] for p in paragraphs)

    assert where in text


@pytest.mark.parametrize(
    ("lang", "limit", "stays"),
    [
        ("en", "12 months", "level, scores"),
        ("kk", "12 ай", "деңгейіңіз, ұпайларыңыз"),
        ("ru", "12 месяцев", "уровень, баллы"),
    ],
)
def test_the_texts_say_what_is_erased_after_12_months_and_what_stays(lang, limit, stays):
    """The nightly job erases content and keeps progress (docs/retention-v1.md): both texts must say so."""
    policy = " ".join(p for _, paragraphs in DOCUMENTS["privacy"][lang] for p in paragraphs).lower()
    consent = current_text().body_md[lang].lower()

    assert limit in policy and stays in policy
    assert limit in consent and stays in consent


@pytest.mark.parametrize(
    ("lang", "bio", "location"),
    [
        ("en", "About you", "approximate location"),
        ("kk", "«Өзім туралы»", "шамамен алынған орналасқан жеріңіз"),
        ("ru", "«О себе»", "примерное местоположение"),
    ],
)
def test_the_policy_names_everything_the_store_forms_declare(lang, bio, location):
    """The forms (uyren-mobile `store/privacy-forms.md`) and the policy must say the same."""
    policy = " ".join(p for _, paragraphs in DOCUMENTS["privacy"][lang] for p in paragraphs)

    for named in (bio, location, "Google", "Firebase", "RevenueCat", "IP"):
        assert named in policy


@pytest.mark.parametrize("lang", ["en", "kk", "ru"])
def test_the_policy_and_the_deletion_page_give_the_same_periods(lang):
    """Crash reports 90 days, usage statistics 14 months (Firebase settings)."""
    policy = " ".join(p for _, paragraphs in DOCUMENTS["privacy"][lang] for p in paragraphs)
    kept = " ".join(PAGE_TEXTS[lang].kept)

    for period in ("90", "14", "RevenueCat"):
        assert period in policy and period in kept


@pytest.mark.parametrize(
    ("lang", "promise"), [("en", "in the app"), ("kk", "қосымшада"), ("ru", "в приложении")]
)
def test_the_policy_does_not_promise_to_show_changes_in_the_app(lang, promise):
    """The app has no such screen: the new text and its date are published in the document itself."""
    _, paragraphs = DOCUMENTS["privacy"][lang][-1]

    assert promise not in " ".join(paragraphs)
