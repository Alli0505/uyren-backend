"""The privacy policy and terms of use as PDFs, open to anyone (the app links them before sign-in)."""

from pathlib import Path
from typing import Annotated

from fastapi import APIRouter
from fastapi import Path as PathParam
from fastapi.responses import FileResponse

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
