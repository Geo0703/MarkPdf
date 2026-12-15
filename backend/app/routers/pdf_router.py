import base64
import json
import logging
import re
import unicodedata
from fastapi import APIRouter, File, Form, HTTPException, Response, UploadFile
from app.schemas.pdf_schemas import (
    BlocoLayout,
    ExportPdfRequest,
    PageTransformResponse,
    ParsePdfResponse,
    PdfToMarkdownResponse,
)
from app.services.page_manager_service import transformar_paginas_pdf
from app.services.pdf_builder import gerar_pdf_de_markdown
from app.services.pdf_cache import cache_pdf_sessao
from app.services.pdf_parser import processar_pdf
from app.services.pdf_to_markdown_service import (
    converter_pdf_para_markdown_limpo,
    gerar_zip_markdown_com_imagens,
)

logger = logging.getLogger(__name__)
router = APIRouter(prefix="/api/pdf", tags=["PDF"])

LIMITE_BYTES = 15 * 1024 * 1024  # 15 MB


def _sanitizar_nome_header(filename: str, extensao_padrao: str = ".pdf") -> str:
    """
    Garante um nome de arquivo estritamente ASCII para o cabeçalho HTTP
    `Content-Disposition`, evitando `UnicodeEncodeError` (HTTP 500) quando o PDF
    original contém travessões (`—`), reticências ou outros caracteres fora do Latin-1.
    """
    normalizado = unicodedata.normalize("NFKD", filename)
    apenas_ascii = normalizado.encode("ascii", "ignore").decode("ascii")
    limpo = re.sub(r'[^A-Za-z0-9._\- ]+', "_", apenas_ascii).strip()
    if not limpo:
        limpo = f"documento-editado{extensao_padrao}"
    if not limpo.lower().endswith(extensao_padrao.lower()):
        limpo = re.sub(r"\.[A-Za-z0-9]{1,5}$", "", limpo) + extensao_padrao
    return limpo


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


@router.post("/to-markdown", response_model=PdfToMarkdownResponse)
async def pdf_para_markdown(
    file: UploadFile | None = File(default=None),
    pdf_cache_key: str | None = Form(default=None),
    filename: str | None = Form(default=None),
    include_page_breaks: bool = Form(default=False),
    include_images: bool = Form(default=False),
    ocr_fallback: bool = Form(default=True),
    response_format: str = Form(default="json"),
):
    """
    Converte um PDF em Markdown limpo (RF-01) usando `pymupdf4llm` + fallback OCR híbrido.
    Aceita upload direto (`file`) ou chave em cache (`pdf_cache_key`), podendo retornar:
    - `json`: objeto `PdfToMarkdownResponse` com estatísticas e imagens em Base64.
    - `markdown`: download direto `.md` (`text/markdown; charset=utf-8`).
    - `zip`: pacote `.zip` contendo o `.md` e a pasta `images/` com as figuras extraídas.
    """
    nome_origem = filename or (file.filename if file else None) or "documento.pdf"
    conteudo: bytes | None = None

    if file is not None:
        conteudo = await file.read()
        if len(conteudo) > LIMITE_BYTES:
            raise HTTPException(status_code=413, detail="O arquivo excede o limite de 15 MB.")
    elif pdf_cache_key:
        conteudo = cache_pdf_sessao.obter(pdf_cache_key)
        if conteudo is None:
            raise HTTPException(status_code=410, detail="PDF_CACHE_MISS")
    else:
        raise HTTPException(
            status_code=400, detail="Envie um arquivo PDF (`file`) ou `pdf_cache_key`."
        )

    try:
        resultado = converter_pdf_para_markdown_limpo(
            conteudo_bytes=conteudo,
            filename=nome_origem,
            include_page_breaks=include_page_breaks,
            include_images=include_images or response_format == "zip",
            ocr_fallback=ocr_fallback,
        )
    except ValueError as erro:
        if str(erro) == "ENCRYPTED_PDF":
            raise HTTPException(
                status_code=422, detail="PDF protegido por senha não é suportado."
            ) from erro
        raise HTTPException(status_code=422, detail=str(erro)) from erro

    if response_format == "markdown":
        nome_seguro = _sanitizar_nome_header(resultado.filename, ".md")
        return Response(
            content=resultado.markdown.encode("utf-8"),
            media_type="text/markdown; charset=utf-8",
            headers={"Content-Disposition": f'attachment; filename="{nome_seguro}"'},
        )

    if response_format == "zip":
        zip_bytes = gerar_zip_markdown_com_imagens(resultado)
        nome_zip = _sanitizar_nome_header(resultado.filename, ".zip")
        return Response(
            content=zip_bytes,
            media_type="application/zip",
            headers={"Content-Disposition": f'attachment; filename="{nome_zip}"'},
        )

    return resultado


@router.post("/export")
async def export_pdf(payload: ExportPdfRequest) -> Response:
    """
    Gera o PDF atualizado a partir do Markdown editado.
    Suporta cache de sessão por `pdf_cache_key`, overlays de imagem/assinatura (RF-06),
    tarjas LGPD definitivas e criptografia AES-256 (RF-08).
    """
    pdf_bytes_resolvidos: bytes | None = None

    if payload.original_pdf_base64:
        try:
            pdf_bytes_resolvidos = base64.b64decode(payload.original_pdf_base64)
        except Exception as erro:
            raise HTTPException(
                status_code=400, detail="PDF original em Base64 inválido."
            ) from erro

        if payload.pdf_cache_key:
            cache_pdf_sessao.salvar(payload.pdf_cache_key, pdf_bytes_resolvidos)
    elif payload.pdf_cache_key and payload.blocks:
        pdf_bytes_resolvidos = cache_pdf_sessao.obter(payload.pdf_cache_key)
        if pdf_bytes_resolvidos is None:
            raise HTTPException(status_code=410, detail="PDF_CACHE_MISS")

    try:
        pdf_bytes = gerar_pdf_de_markdown(
            payload, pdf_bytes_override=pdf_bytes_resolvidos
        )
    except ValueError as erro:
        raise HTTPException(status_code=422, detail=str(erro)) from erro
    except Exception as erro:
        # Nunca registrar senha ou conteúdo sensível nos logs (RN-08.2)
        logger.exception("Falha ao exportar PDF '%s'", payload.filename)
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


@router.post("/pages/transform", response_model=PageTransformResponse)
async def transformar_paginas(
    file: UploadFile | None = File(default=None),
    pdf_cache_key: str | None = Form(default=None),
    filename: str = Form(default="documento.pdf"),
    order: str | None = Form(default=None),
    rotations: str | None = Form(default=None),
    merge_after_page: int | None = Form(default=None),
    blocks: str | None = Form(default=None),
    markdown: str | None = Form(default=None),
    merge_pdfs: list[UploadFile] | None = File(default=None),
) -> PageTransformResponse:
    """
    Reordena, gira, exclui ou mescla páginas de um PDF preservando edições existentes (RF-05).
    """
    pdf_base: bytes | None = None
    if file is not None:
        pdf_base = await file.read()
        if len(pdf_base) > LIMITE_BYTES:
            raise HTTPException(status_code=413, detail="O arquivo excede o limite de 15 MB.")
    elif pdf_cache_key:
        pdf_base = cache_pdf_sessao.obter(pdf_cache_key)
        if pdf_base is None:
            raise HTTPException(status_code=410, detail="PDF_CACHE_MISS")
    else:
        raise HTTPException(
            status_code=400, detail="Envie um arquivo PDF (`file`) ou `pdf_cache_key`."
        )

    try:
        ordem_parsed: list[int] | None = json.loads(order) if order else None
        rotacoes_raw: dict[str, int] = json.loads(rotations) if rotations else {}
        rotacoes_parsed = {int(k): int(v) for k, v in rotacoes_raw.items()}
        blocos_parsed = (
            [BlocoLayout(**item) for item in json.loads(blocks)] if blocks else None
        )
    except Exception as erro:
        raise HTTPException(status_code=400, detail=f"Parâmetros JSON inválidos: {erro}") from erro

    bytes_mesclar: list[bytes] = []
    for arquivo_extra in merge_pdfs or []:
        bytes_mesclar.append(await arquivo_extra.read())

    try:
        return transformar_paginas_pdf(
            pdf_base_bytes=pdf_base,
            filename=filename,
            order=ordem_parsed,
            rotations=rotacoes_parsed,
            merge_pdfs=bytes_mesclar,
            merge_after_page=merge_after_page,
            blocos_atuais=blocos_parsed,
            markdown_atual=markdown,
        )
    except ValueError as erro:
        codigo = str(erro)
        if codigo == "MERGE_SIZE_LIMIT_EXCEEDED":
            raise HTTPException(
                status_code=413,
                detail="A soma dos arquivos na mesclagem excede o limite de 15 MB.",
            ) from erro
        if codigo == "EMPTY_DOCUMENT_NOT_ALLOWED":
            raise HTTPException(
                status_code=422,
                detail="O documento precisa manter pelo menos 1 página.",
            ) from erro
        if codigo == "ENCRYPTED_PDF":
            raise HTTPException(
                status_code=422, detail="PDF protegido por senha não é suportado."
            ) from erro
        raise HTTPException(status_code=422, detail=codigo) from erro


@router.delete("/cache/{pdf_cache_key}", status_code=204)
async def limpar_cache_pdf(pdf_cache_key: str) -> Response:
    """
    Remove imediatamente o PDF da memória RAM do servidor (RF-08 / RN-08.5).
    Retorna sempre HTTP 204 No Content (operação idempotente).
    """
    cache_pdf_sessao.remover(pdf_cache_key)
    return Response(status_code=204)
