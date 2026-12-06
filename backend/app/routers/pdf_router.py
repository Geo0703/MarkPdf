from fastapi import APIRouter, File, Form, HTTPException, Response, UploadFile
from app.schemas.pdf_schemas import ExportPdfRequest, ParsePdfResponse
from app.services.pdf_builder import gerar_pdf_de_markdown
from app.services.pdf_parser import processar_pdf

router = APIRouter(prefix="/api/pdf", tags=["PDF"])

LIMITE_BYTES = 15 * 1024 * 1024  # 15 MB


@router.post("/parse", response_model=ParsePdfResponse)
async def parse_pdf(
    file: UploadFile = File(...),
    ocr_mode: str = Form("auto"),
    ocr_lang: str = Form("por+eng"),
) -> ParsePdfResponse:
    """Recebe um PDF via multipart/form-data e retorna Markdown, seções e imagens."""
    if not file.filename or not file.filename.lower().endswith(".pdf"):
        raise HTTPException(status_code=400, detail="Envie apenas arquivos .pdf válidos.")

    conteudo = await file.read()
    if len(conteudo) > LIMITE_BYTES:
        raise HTTPException(status_code=413, detail="O arquivo excede o limite de 15 MB.")

    try:
        return processar_pdf(
            conteudo_bytes=conteudo,
            filename=file.filename,
            ocr_mode=ocr_mode,
            ocr_lang=ocr_lang,
        )
    except ValueError as erro:
        if str(erro) == "ENCRYPTED_PDF":
            raise HTTPException(
                status_code=422, detail="PDF protegido por senha não é suportado."
            ) from erro
        raise HTTPException(status_code=422, detail=str(erro)) from erro


@router.post("/export")
async def export_pdf(payload: ExportPdfRequest) -> Response:
    """Gera um novo PDF formatado a partir do Markdown editado e assets de imagem."""
    pdf_bytes = gerar_pdf_de_markdown(payload)
    nome_seguro = payload.filename.replace('"', "")
    return Response(
        content=pdf_bytes,
        media_type="application/pdf",
        headers={"Content-Disposition": f'attachment; filename="{nome_seguro}"'},
    )
