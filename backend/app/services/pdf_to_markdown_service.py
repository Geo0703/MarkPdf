import base64
import io
import re
import zipfile
import fitz  # PyMuPDF
import pymupdf4llm
from app.schemas.pdf_schemas import (
    AssetImagem,
    PdfToMarkdownResponse,
    PdfToMarkdownStats,
)
from app.services.ocr_service import executar_ocr_pagina
from app.services.pdf_parser import (
    LIMIAR_TEXTO_NATIVO,
    _detectar_encoding_corrompido,
    _sanitizar_texto_extraido,
)

# Remove qualquer comentário interno de mapeamento de bloco (RN-01.1)
REGEX_COMENTARIO_BLOCO = re.compile(r"<!--\s*block:[a-zA-Z0-9_-]+\s*-->\s*")
REGEX_MAGIC_PDF = b"%PDF-"


def _calcular_estatisticas(markdown: str) -> PdfToMarkdownStats:
    """Calcula contagem de caracteres, palavras e estimativa de tokens (~4 chars/token)."""
    chars = len(markdown)
    palavras = len(markdown.split())
    tokens = max(1, (chars + 3) // 4) if chars > 0 else 0
    return PdfToMarkdownStats(chars=chars, words=palavras, estimated_tokens=tokens)


def converter_pdf_para_markdown_limpo(
    conteudo_bytes: bytes,
    filename: str,
    include_page_breaks: bool = False,
    include_images: bool = False,
    ocr_fallback: bool = True,
    ocr_lang: str = "por+eng",
) -> PdfToMarkdownResponse:
    """
    Converte um PDF em Markdown limpo (RF-01) usando `pymupdf4llm.to_markdown()`
    com fallback automático de OCR (Tesseract por+eng) em páginas escaneadas ou
    com ToUnicode CMap corrompido, garantindo normalização NFKC e ausência total
    de marcadores internos `<!-- block:... -->`.
    """
    if not conteudo_bytes or not conteudo_bytes.lstrip().startswith(REGEX_MAGIC_PDF):
        raise ValueError("Arquivo inválido: cabeçalho mágico %PDF- ausente.")

    doc = fitz.open(stream=conteudo_bytes, filetype="pdf")
    if doc.is_encrypted:
        doc.close()
        raise ValueError("ENCRYPTED_PDF")

    total_paginas = len(doc)
    partes_paginas: list[str] = []
    paginas_ocr: list[int] = []
    imagens: list[AssetImagem] = []
    contador_imagens = 0

    try:
        for idx_pagina, pagina in enumerate(doc):
            numero_pagina = idx_pagina + 1
            texto_bruto = _sanitizar_texto_extraido(pagina.get_text("text")).strip()
            encoding_corrompido = _detectar_encoding_corrompido(texto_bruto)
            precisa_ocr = ocr_fallback and (
                len(texto_bruto) < LIMIAR_TEXTO_NATIVO or encoding_corrompido
            )

            if precisa_ocr:
                md_pagina = _sanitizar_texto_extraido(
                    executar_ocr_pagina(pagina, idioma=ocr_lang)
                ).strip()
                paginas_ocr.append(numero_pagina)
            else:
                try:
                    md_bruto = pymupdf4llm.to_markdown(doc, pages=[idx_pagina])
                    md_pagina = _sanitizar_texto_extraido(md_bruto).strip()
                except Exception:
                    md_pagina = texto_bruto

            # Garante remoção absoluta de marcadores internos (RN-01.1)
            md_pagina = REGEX_COMENTARIO_BLOCO.sub("", md_pagina).strip()

            # Extração opcional de imagens para compor pacote .zip (RN-01.3 / RF-01)
            refs_imagens: list[str] = []
            if include_images:
                for img_info in pagina.get_images(full=True):
                    xref = img_info[0]
                    base_img = doc.extract_image(xref)
                    if not base_img or not base_img.get("image"):
                        continue
                    contador_imagens += 1
                    asset_id = f"img-{contador_imagens}"
                    ext = base_img.get("ext", "png")
                    mime = f"image/{'jpeg' if ext in ('jpg', 'jpeg') else ext}"
                    nome_img = f"{asset_id}.{ext}"
                    b64 = base64.b64encode(base_img["image"]).decode("ascii")
                    imagens.append(
                        AssetImagem(
                            id=asset_id,
                            filename=nome_img,
                            mime_type=mime,
                            page=numero_pagina,
                            data_base64=b64,
                        )
                    )
                    refs_imagens.append(f"![Figura {contador_imagens}](images/{nome_img})")

            if refs_imagens:
                bloco_imgs = "\n\n".join(refs_imagens)
                md_pagina = f"{md_pagina}\n\n{bloco_imgs}".strip()

            if md_pagina:
                partes_paginas.append(md_pagina)
    finally:
        doc.close()

    separador = "\n\n---\n\n" if include_page_breaks else "\n\n"
    markdown_final = separador.join(partes_paginas).strip()
    if markdown_final:
        markdown_final += "\n"

    if not paginas_ocr:
        modo = "native_text"
    elif len(paginas_ocr) == total_paginas:
        modo = "ocr"
    else:
        modo = "hybrid"

    nome_md = re.sub(r"\.pdf$", "", filename, flags=re.IGNORECASE) + ".md"
    return PdfToMarkdownResponse(
        filename=nome_md,
        markdown=markdown_final,
        page_count=total_paginas,
        extraction_mode=modo,
        stats=_calcular_estatisticas(markdown_final),
        images=imagens,
    )


def gerar_zip_markdown_com_imagens(resultado: PdfToMarkdownResponse) -> bytes:
    """
    Empacota o arquivo `.md` limpo e todas as imagens extraídas na pasta `images/`
    dentro de um arquivo `.zip` em memória pronto para download (RF-01).
    """
    buffer = io.BytesIO()
    with zipfile.ZipFile(buffer, mode="w", compression=zipfile.ZIP_DEFLATED) as zf:
        zf.writestr(resultado.filename, resultado.markdown.encode("utf-8"))
        for img in resultado.images:
            dados_img = base64.b64decode(img.data_base64)
            zf.writestr(f"images/{img.filename}", dados_img)
    return buffer.getvalue()
