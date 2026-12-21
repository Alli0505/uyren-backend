"""Builds the public account-deletion pages: self-contained HTML in each language, no scripts."""

import html
from collections.abc import Iterable
from urllib.parse import quote

from app.modules.legal.delete_account_google_texts import GOOGLE_TEXTS, Message
from app.modules.legal.delete_account_texts import APP_STEPS_ID, EMAIL_ID, PAGE_TEXTS, PageText
from app.modules.legal.texts import CONTACT, LANGS, Lang


def _headers(form_action: str) -> dict[str, str]:
    """The pages need only their own inline styles, and the confirmation its own form."""
    return {
        "Content-Security-Policy": "default-src 'none'; style-src 'unsafe-inline'; base-uri 'none'; "
        f"form-action {form_action}; frame-ancestors 'none'",
        "X-Content-Type-Options": "nosniff",
        "Referrer-Policy": "no-referrer",
    }


SECURITY_HEADERS = _headers("'none'")
CONFIRM_HEADERS = _headers("'self'")

# Google's own mark, as its sign-in button rules ask.
_GOOGLE_MARK = (
    '<svg viewBox="0 0 48 48" width="20" height="20" aria-hidden="true">'
    '<path fill="#EA4335" d="M24 9.5c3.54 0 6.71 1.22 9.21 3.6l6.85-6.85C35.9 2.38 30.47 0 24 0 14.62 0 '
    '6.51 5.38 2.56 13.22l7.98 6.19C12.43 13.72 17.74 9.5 24 9.5z"/>'
    '<path fill="#4285F4" d="M46.98 24.55c0-1.57-.15-3.09-.38-4.55H24v9.02h12.94c-.58 2.96-2.26 5.48-4.78 '
    '7.18l7.73 6c4.51-4.18 7.09-10.36 7.09-17.65z"/>'
    '<path fill="#FBBC05" d="M10.53 28.59c-.48-1.45-.76-2.99-.76-4.59s.27-3.14.76-4.59l-7.98-6.19C.92 16.46 '
    '0 20.12 0 24c0 3.88.92 7.54 2.56 10.78l7.97-6.19z"/>'
    '<path fill="#34A853" d="M24 48c6.48 0 11.93-2.13 15.89-5.81l-7.73-6c-2.15 1.45-4.92 2.3-8.16 2.3-6.26 '
    '0-11.57-4.22-13.47-9.91l-7.98 6.19C6.51 42.62 14.62 48 24 48z"/></svg>'
)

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
button.button{width:100%;border:0;font:inherit;font-weight:600;cursor:pointer}
.danger{background:#C62839}
.google{display:flex;align-items:center;justify-content:center;gap:12px;background:#fff;color:#1F1F1F;
border:1px solid #747775}
.links a{display:block;padding:10px 0;text-align:center}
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


def _document(lang: Lang, title: str, body: str) -> str:
    return f"""<!doctype html>
<html lang="{lang}">
<head>
<meta charset="utf-8">
<meta name="viewport" content="width=device-width,initial-scale=1">
<meta name="color-scheme" content="light dark">
<title>{title}</title>
<style>{_STYLE}</style>
</head>
<body>
<main>
{body}
</main>
</body>
</html>
"""


def _google_section(lang: Lang) -> str:
    text = GOOGLE_TEXTS[lang]
    return f"""<section class="way">
<h2>{text.title}</h2>
<p>{text.intro}</p>
<a class="button google" href="{page_path(lang)}/google">{_GOOGLE_MARK}{text.button}</a>
</section>
"""


def render_page(lang: Lang, with_google: bool = False) -> str:
    text = PAGE_TEXTS[lang]
    body = f"""<nav>{_language_links(lang)}</nav>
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
{_google_section(lang) if with_google else ""}<section class="way" id="{EMAIL_ID}">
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
<footer><a href="/legal/{lang}/privacy.pdf">{text.policy}</a></footer>"""
    return _document(lang, text.title, body)


def render_confirm(lang: Lang, name: str | None, ticket: str) -> str:
    """Shows whose account was found. `name` is what the learner typed, so it is escaped."""
    text = GOOGLE_TEXTS[lang]
    account = f"<p>{text.account}: <b>{html.escape(name)}</b></p>" if name else ""
    body = f"""<h1>{text.confirm_title}</h1>
<section class="way">
{account}
<p>{text.confirm_body}</p>
<form method="post" action="{page_path(lang)}/confirm">
<input type="hidden" name="ticket" value="{html.escape(ticket)}">
<button class="button danger">{text.confirm_button}</button>
</form>
<div class="links">
<a href="{page_path(lang)}">{text.cancel}</a>
<a href="{page_path(lang)}/google">{text.other_account}</a>
</div>
</section>"""
    return _document(lang, text.confirm_title, body)


def render_message(lang: Lang, message: Message, retry: bool) -> str:
    text = GOOGLE_TEXTS[lang]
    again = f'<a class="button" href="{page_path(lang)}/google">{text.retry}</a>' if retry else ""
    body = f"""<h1>{message.title}</h1>
<p>{message.body}</p>
{again}
<p><a href="{page_path(lang)}">{text.back}</a></p>"""
    return _document(lang, message.title, body)
