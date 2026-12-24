"""Builds the privacy policy and terms PDFs from `app/modules/legal/texts.py`.

Run after changing the texts, then commit the PDFs: `uv run python -m scripts.legal_pdfs`.
Needs Google Chrome (headless print to PDF); set CHROME to its binary if it is not in the usual place.
"""

import html
import os
import subprocess
import sys
import tempfile
from pathlib import Path

from app.modules.legal.texts import DOCUMENTS, DRAFT_NOTE, LANGS, PAGES, TITLES, UPDATED, UPDATED_LABEL

OUT_DIR = Path(__file__).resolve().parent.parent / "app" / "modules" / "legal" / "pdfs"
DEFAULT_CHROME = "/Applications/Google Chrome.app/Contents/MacOS/Google Chrome"

STYLE = """
@page { size: A4; margin: 22mm 20mm; }
body { font-family: -apple-system, "Helvetica Neue", Arial, sans-serif; color: #141a33; font-size: 11pt;
       line-height: 1.5; }
h1 { font-size: 22pt; margin: 0 0 4pt; color: #2453ff; }
.meta { color: #5b6380; font-size: 9.5pt; margin-bottom: 18pt; }
h2 { font-size: 12.5pt; margin: 16pt 0 4pt; break-after: avoid; }
p { margin: 0 0 6pt; }
"""


def render_html(page: str, lang: str) -> str:
    title = html.escape(TITLES[page][lang])
    parts = [
        f'<!DOCTYPE html><html lang="{lang}"><head><meta charset="utf-8">',
        f"<title>Uyren · {title}</title><style>{STYLE}</style></head><body>",
        f"<h1>{title}</h1>",
        f'<div class="meta">Uyren · {UPDATED_LABEL[lang]}: {UPDATED[page][lang]} · '
        f"{html.escape(DRAFT_NOTE[lang])}</div>",
    ]
    for heading, paragraphs in DOCUMENTS[page][lang]:
        if heading:
            parts.append(f"<h2>{html.escape(heading)}</h2>")
        parts.extend(f"<p>{html.escape(text)}</p>" for text in paragraphs)
    parts.append("</body></html>")
    return "".join(parts)


def print_pdf(chrome: str, source: Path, target: Path) -> None:
    subprocess.run(  # noqa: S603 (a fixed local binary on our own file)
        [
            chrome,
            "--headless",
            "--disable-gpu",
            "--no-pdf-header-footer",
            f"--print-to-pdf={target}",
            source.as_uri(),
        ],
        check=True,
        capture_output=True,
    )


def main() -> int:
    chrome = os.environ.get("CHROME", DEFAULT_CHROME)
    if not Path(chrome).exists():
        print(f"Chrome not found at {chrome}; set CHROME", file=sys.stderr)
        return 1
    OUT_DIR.mkdir(parents=True, exist_ok=True)
    with tempfile.TemporaryDirectory() as tmp:
        for page in PAGES:
            for lang in LANGS:
                source = Path(tmp) / f"{page}-{lang}.html"
                source.write_text(render_html(page, lang), encoding="utf-8")
                target = OUT_DIR / f"{page}-{lang}.pdf"
                print_pdf(chrome, source, target)
                print(f"wrote {target.name}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
