"""The privacy policy and terms of use as PDFs, and the account-deletion page. Open to anyone: the app links
the PDFs before sign-in, and Google Play links the page."""

from pathlib import Path
from typing import Annotated

from fastapi import APIRouter
from fastapi import Path as PathParam
from fastapi.responses import FileResponse, HTMLResponse

from app.core.deps import SettingsDep
from app.modules.legal.delete_account import SECURITY_HEADERS, render_page
from app.modules.legal.texts import Lang, Page

PDF_DIR = Path(__file__).resolve().parent / "pdfs"
CACHE_SECONDS = 3600

router = APIRouter(prefix="/legal", tags=["legal"])


@router.get("/{lang}/{page}.pdf")
async def legal_pdf(lang: Annotated[Lang, PathParam()], page: Annotated[Page, PathParam()]) -> FileResponse:
    return FileResponse(
        PDF_DIR / f"{page}-{lang}.pdf",
        media_type="application/pdf",
        content_disposition_type="inline",
        filename=f"uyren-{page}-{lang}.pdf",
        headers={"Cache-Control": f"public, max-age={CACHE_SECONDS}"},
    )


@router.head("/{lang}/delete-account", include_in_schema=False)  # link checkers may ask with HEAD
@router.get("/{lang}/delete-account")
async def delete_account_page(lang: Annotated[Lang, PathParam()], settings: SettingsDep) -> HTMLResponse:
    return HTMLResponse(
        render_page(lang, with_google=settings.google_web_client_id is not None),
        headers={"Cache-Control": f"public, max-age={CACHE_SECONDS}", **SECURITY_HEADERS},
    )
