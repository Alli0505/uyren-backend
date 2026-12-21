"""Builds the public account-deletion page: one self-contained HTML file per language, no scripts."""

import html
from collections.abc import Iterable
from urllib.parse import quote

from app.modules.legal.delete_account_texts import APP_STEPS_ID, EMAIL_ID, PAGE_TEXTS, PageText
from app.modules.legal.texts import CONTACT, LANGS, Lang

# The page needs only its own inline styles.
SECURITY_HEADERS = {
    "Content-Security-Policy": "default-src 'none'; style-src 'unsafe-inline'; base-uri 'none'; "
    "form-action 'none'; frame-ancestors 'none'",
    "X-Content-Type-Options": "nosniff",
    "Referrer-Policy": "no-referrer",
}

# Colours are the app's own (uyren-mobile, DESIGN.md).
_STYLE = """
:root{--ground:#EEF2F8;--ink:#0F1733;--soft:#4B5675;--link:#2449D6;--button:#2F5BFF;--card:#fff;--note:#FFF0CC}
@media (prefers-color-scheme:dark){
:root{--ground:#0F1733;--ink:#EEF2F8;--soft:#B4BDD6;--link:#9CB8FF;--button:#2F5BFF;
--card:#1B2547;--note:#3B3420}}
*{box-sizing:border-box}
body{margin:0;background:var(--ground);color:var(--ink);
font:17px/1.5 -apple-system,system-ui,Roboto,sans-serif;
overflow-wrap:break-word;-webkit-text-size-adjust:100%}
main{max-width:640px;margin:0 auto;padding:16px 20px 48px}
nav{display:flex;flex-wrap:wrap;gap:0 20px}
nav>*{padding:10px 0;font-size:16px}
nav span{font-weight:600}
a{color:var(--link)}
h1{font-size:30px;line-height:1.2;margin:16px 0 12px}
h2{font-size:21px;line-height:1.3;margin:0 0 8px}
p{margin:0 0 12px}
section{margin-top:32px}
section>:last-child{margin-bottom:0}
.way{background:var(--card);border-radius:20px;padding:20px;margin-top:16px}
.note{background:var(--note);border-radius:20px;padding:20px;margin-top:20px}
ol,ul{margin:0 0 12px;padding-left:24px}
li{margin-bottom:8px}
li::marker{color:var(--soft)}
.button{display:block;background:var(--button);color:#fff;text-align:center;text-decoration:none;font-weight:600;
padding:14px 20px;border-radius:14px;margin:16px 0}
footer{margin-top:32px}
"""


def page_path(lang: Lang) -> str:
    return f"/legal/{lang}/delete-account"


def _items(items: Iterable[str]) -> str:
    return "".join(f"<li>{item}</li>" for item in items)


def _mailto(text: PageText) -> str:
    lines = [text.email_opening, "", *(f"{detail}: " for detail in text.email_details)]
    link = f"mailto:{CONTACT}?subject={quote(text.email_subject)}&body={quote('\r\n'.join(lines))}"
    return html.escape(link)


def _language_links(current: Lang) -> str:
    return "".join(
        f'<span aria-current="page">{PAGE_TEXTS[lang].language}</span>'
        if lang == current
        else f'<a href="{page_path(lang)}" hreflang="{lang}" lang="{lang}">{PAGE_TEXTS[lang].language}</a>'
        for lang in LANGS
    )


def render_page(lang: Lang) -> str:
    text = PAGE_TEXTS[lang]
    return f"""<!doctype html>
<html lang="{lang}">
<head>
<meta charset="utf-8">
<meta name="viewport" content="width=device-width,initial-scale=1">
<meta name="color-scheme" content="light dark">
<title>{text.title}</title>
<style>{_STYLE}</style>
</head>
<body>
<main>
<nav>{_language_links(lang)}</nav>
<h1>{text.title}</h1>
<p>{text.intro}</p>
<section class="note">
<h2>{text.subscription_title}</h2>
<p>{text.subscription}</p>
</section>
<section class="way" id="{APP_STEPS_ID}">
<h2>{text.app_title}</h2>
<ol>{_items(text.app_steps)}</ol>
<p>{text.app_result}</p>
</section>
<section class="way" id="{EMAIL_ID}">
<h2>{text.email_title}</h2>
<p>{text.email_intro}</p>
<ul>{_items(text.email_details)}</ul>
<a class="button" href="{_mailto(text)}">{text.email_button}</a>
<p>{text.email_after}</p>
</section>
<section>
<h2>{text.deleted_title}</h2>
<ul>{_items(text.deleted)}</ul>
<p>{text.deleted_when}</p>
</section>
<section>
<h2>{text.kept_title}</h2>
<ul>{_items(text.kept)}</ul>
</section>
<footer><a href="/legal/{lang}/privacy.pdf">{text.policy}</a></footer>
</main>
</body>
</html>
"""
