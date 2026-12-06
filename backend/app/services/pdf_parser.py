import base64
import re
import fitz  # PyMuPDF
from app.schemas.pdf_schemas import AssetImagem, ParsePdfResponse, SecaoDocumento
from app.services.ocr_service import executar_ocr_pagina

# Limiar mínimo de caracteres para considerar que a página possui texto nativo
LIMIAR_TEXTO_NATIVO = 20


def extrair_secoes_markdown(markdown: str) -> list[SecaoDocumento]:
    """
    Mapeia todos os cabeçalhos (#, ##, ###) do Markdown com seus intervalos de linha.
    Essa estrutura alimenta tanto o índice quanto o módulo de Skill IA (Fase 2).
    """
    linhas = markdown.splitlines()
    cabecalhos: list[tuple[int, int, str]] = []

    for indice, linha in enumerate(linhas, start=1):
        match = re.match(r"^(#{1,6})\s+(.+)$", linha.strip())
        if match:
            cabecalhos.append((indice, len(match.group(1)), match.group(2).strip()))

    secoes: list[SecaoDocumento] = []
    for idx, (linha_inicio, nivel, titulo) in enumerate(cabecalhos):
        linha_fim = cabecalhos[idx + 1][0] - 1 if idx + 1 < len(cabecalhos) else len(linhas)
        secoes.append(
            SecaoDocumento(
                id=f"sec-{idx + 1}",
                title=titulo,
                level=nivel,
                startLine=linha_inicio,
                endLine=max(linha_inicio, linha_fim),
            )
        )
    return secoes


def processar_pdf(
    conteudo_bytes: bytes,
    filename: str,
    ocr_mode: str = "auto",
    ocr_lang: str = "por+eng",
) -> ParsePdfResponse:
    """
    Converte um PDF em Markdown estruturado, extrai imagens embutidas como assets Base64
    e aplica fallback automático de OCR em páginas escaneadas.
    """
    doc = fitz.open(stream=conteudo_bytes, filetype="pdf")
    if doc.is_encrypted:
        doc.close()
        raise ValueError("ENCRYPTED_PDF")

    partes_markdown: list[str] = []
    assets: list[AssetImagem] = []
    paginas_ocr: list[int] = []
    avisos: list[str] = []
    contador_imagens = 0

    for numero_pagina, pagina in enumerate(doc, start=1):
        texto_nativo = pagina.get_text("text").strip()
        precisa_ocr = ocr_mode == "force" or (
            ocr_mode == "auto" and len(texto_nativo) < LIMIAR_TEXTO_NATIVO
        )

        if precisa_ocr:
            texto_extraido = executar_ocr_pagina(pagina, idioma=ocr_lang)
            paginas_ocr.append(numero_pagina)
            avisos.append(
                f"A página {numero_pagina} foi processada via OCR ({ocr_lang})."
            )
        else:
            texto_extraido = texto_nativo

        bloco_pagina = [f"## Página {numero_pagina}", "", texto_extraido]

        # Extrai imagens embutidas e adiciona referência protegida asset://img-N
        for img_info in pagina.get_images(full=True):
            xref = img_info[0]
            base_img = doc.extract_image(xref)
            if not base_img or not base_img.get("image"):
                continue

            contador_imagens += 1
            asset_id = f"img-{contador_imagens}"
            ext = base_img.get("ext", "png")
            mime = f"image/{'jpeg' if ext in ('jpg', 'jpeg') else ext}"
            b64 = base64.b64encode(base_img["image"]).decode("ascii")

            assets.append(
                AssetImagem(
                    id=asset_id,
                    filename=f"{asset_id}.{ext}",
                    mime_type=mime,
                    page=numero_pagina,
                    data_base64=b64,
                )
            )
            bloco_pagina.append(f"\n![Figura {contador_imagens}](asset://{asset_id})")

        partes_markdown.append("\n".join(bloco_pagina))

    total_paginas = len(doc)
    doc.close()

    markdown_final = "\n\n".join(partes_markdown).strip() + "\n"
    if not paginas_ocr:
        modo = "native_text"
    elif len(paginas_ocr) == total_paginas:
        modo = "ocr"
    else:
        modo = "hybrid"

    return ParsePdfResponse(
        filename=filename,
        page_count=total_paginas,
        extraction_mode=modo,
        ocr_pages=paginas_ocr,
        warnings=avisos,
        markdown=markdown_final,
        sections=extrair_secoes_markdown(markdown_final),
        assets=assets,
    )
