"""The public account-deletion page, which Google Play opens from the Data safety form."""

import re
from urllib.parse import parse_qs, unquote, urlsplit

import pytest

from app.modules.legal.delete_account import render_page
from app.modules.legal.delete_account_texts import (
    APP_STEPS_ID,
    EMAIL_ID,
    GOOGLE_PLAY_SUBSCRIPTIONS,
    PAGE_TEXTS,
)
from app.modules.legal.texts import CONTACT, LANGS

ALL_LANGS = pytest.mark.parametrize("lang", ["en", "kk", "ru"])

# The labels on the app's own screens (uyren-mobile, lib/l10n): the steps must name the same buttons.
APP_LABELS = {
    "en": ("Profile", "Delete account", "Yes, delete"),
    "kk": ("Профиль", "Аккаунтты жою", "Иә, жою"),
    "ru": ("Профиль", "Удалить аккаунт", "Да, удалить"),
}


def _mailto(html: str) -> str:
    links = re.findall(r'href="(mailto:[^"]+)"', html)
    assert links
    return links[0].replace("&amp;", "&")


@ALL_LANGS
async def test_the_page_opens_in_each_language_without_sign_in(client, lang):
    response = await client.get(f"/legal/{lang}/delete-account")

    assert response.status_code == 200
    assert response.headers["content-type"] == "text/html; charset=utf-8"
    assert f'<html lang="{lang}">' in response.text
    assert "Uyren" in response.text


async def test_a_link_checker_may_ask_with_head(client):
    response = await client.head("/legal/en/delete-account")

    assert response.status_code == 200
    assert response.content == b""


async def test_an_unknown_language_is_not_found(client):
    assert (await client.get("/legal/de/delete-account")).status_code in (404, 422)


@ALL_LANGS
async def test_the_page_loads_nothing_else_and_runs_no_scripts(client, lang):
    response = await client.get(f"/legal/{lang}/delete-account")

    assert "default-src 'none'" in response.headers["content-security-policy"]
    assert "<script" not in response.text
    assert " src=" not in response.text


@ALL_LANGS
def test_the_app_steps_name_the_buttons_the_app_shows(lang):
    html = render_page(lang)
    steps = html.split(f'id="{APP_STEPS_ID}"')[1].split("</section>")[0]

    for label in APP_LABELS[lang]:
        assert f"<b>{label}</b>" in steps


@ALL_LANGS
def test_someone_without_the_app_can_ask_by_email(lang):
    html = render_page(lang)
    section = html.split(f'id="{EMAIL_ID}"')[1].split("</section>")[0]
    link = urlsplit(_mailto(section))
    query = parse_qs(link.query)

    assert unquote(link.path) == CONTACT
    assert "Uyren" in query["subject"][0]
    # Every detail we ask for is a line to fill in, in the learner's language.
    for detail in PAGE_TEXTS[lang].email_details:
        assert detail in query["body"][0]


@ALL_LANGS
def test_both_ways_to_delete_come_before_the_small_print(lang):
    html = render_page(lang)
    text = PAGE_TEXTS[lang]

    ways = [html.index(f'id="{APP_STEPS_ID}"'), html.index(f'id="{EMAIL_ID}"')]
    assert max(ways) < html.index(text.deleted_title) < html.index(text.kept_title)


@ALL_LANGS
def test_the_page_says_what_is_kept_and_for_how_long(lang):
    html = render_page(lang)
    kept = html.split(f"<h2>{PAGE_TEXTS[lang].kept_title}</h2>")[1].split("</section>")[0]

    assert "Kaspi" in kept
    assert "30" in kept  # backup copies, in days
    assert "90" in kept  # crash reports, in days
    assert "14" in kept  # usage statistics, in months
    assert "RevenueCat" in kept  # our purge does not reach it


@ALL_LANGS
def test_a_store_subscription_must_be_cancelled_separately(lang):
    html = render_page(lang)

    assert "App Store" in html
    assert f'href="{GOOGLE_PLAY_SUBSCRIPTIONS}"' in html


@ALL_LANGS
def test_each_page_links_to_the_other_languages_and_its_policy(lang):
    html = render_page(lang)

    for other in LANGS:
        assert (f'href="/legal/{other}/delete-account"' in html) == (other != lang)
    assert f'href="/legal/{lang}/privacy.pdf"' in html


def test_every_language_says_the_same_things():
    lists = ("app_steps", "email_details", "deleted", "kept")
    for name in lists:
        assert len({len(getattr(PAGE_TEXTS[lang], name)) for lang in LANGS}) == 1
