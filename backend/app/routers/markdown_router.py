import logging
from fastapi import APIRouter, HTTPException, Response
from app.routers.pdf_router import _sanitizar_nome_header
from app.schemas.pdf_schemas import MarkdownToPdfRequest
from app.services.markdown_pdf_service import (
    TEMAS_DISPONIVEIS,
    gerar_pdf_de_markdown_tematizado,
)

logger = logging.getLogger(__name__)
router = APIRouter(prefix="/api/markdown", tags=["Markdown → PDF"])


@router.get("/themes")
async def listar_temas_markdown() -> list[dict[str, str]]:
    """Lista os 5 temas visuais disponíveis para geração de PDF a partir de Markdown (RF-02)."""
    return TEMAS_DISPONIVEIS


@router.post("/to-pdf")
async def markdown_para_pdf(payload: MarkdownToPdfRequest) -> Response:
    """
    Converte Markdown GFM em PDF profissional estilizado com temas CSS (RF-02).
    Valida limite de 2 MB (HTTP 413), sanitiza HTML bruto e bloqueia SSRF no WeasyPrint.
    """
    try:
        pdf_bytes = gerar_pdf_de_markdown_tematizado(payload)
    except ValueError as erro:
        if str(erro) == "MARKDOWN_TOO_LARGE":
            raise HTTPException(
                status_code=413,
                detail="O conteúdo Markdown excede o limite de 2 MB.",
            ) from erro
        raise HTTPException(status_code=422, detail=str(erro)) from erro
    except Exception as erro:
        logger.exception("Falha ao gerar PDF a partir de Markdown '%s'", payload.filename)
        raise HTTPException(
            status_code=500,
            detail=f"Falha ao gerar PDF ({type(erro).__name__}): {erro}",
        ) from erro

    nome_seguro = _sanitizar_nome_header(payload.filename, ".pdf")
    return Response(
        content=pdf_bytes,
        media_type="application/pdf",
        headers={"Content-Disposition": f'attachment; filename="{nome_seguro}"'},
    )
