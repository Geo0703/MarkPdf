import base64
import re
import fitz  # PyMuPDF
from markdown_it import MarkdownIt
from weasyprint import HTML
from app.schemas.pdf_schemas import BlocoLayout, ExportPdfRequest

REGEX_MARCADOR_BLOCO = re.compile(r"<!--\s*block:([a-zA-Z0-9_-]+)\s*-->")
REGEX_IMAGEM_ASSET = re.compile(r"!\[[^\]]*\]\(asset://[^)]+\)")


def _extrair_blocos_editados(markdown: str) -> dict[str, str]:
    """
    Lê o Markdown editado e devolve um dicionário `{block_id: conteudo_atual}`.
    Remove referências `![Figura](asset://...)` anexadas ao final de um bloco para
    não alterar imagens originais do PDF.
    """
    matches = list(REGEX_MARCADOR_BLOCO.finditer(markdown))
    blocos_editados: dict[str, str] = {}

    for idx, match in enumerate(matches):
        block_id = match.group(1)
        inicio = match.end()
        fim = matches[idx + 1].start() if idx + 1 < len(matches) else len(markdown)
        trecho = markdown[inicio:fim]
        # Remove marcadores de imagem (as imagens reais ficam intactas no PDF original)
        trecho_sem_imgs = REGEX_IMAGEM_ASSET.sub("", trecho).strip()
        blocos_editados[block_id] = trecho_sem_imgs

    return blocos_editados


def _normalizar_comparacao(texto: str) -> str:
    """Normaliza quebras de linha e espaços nas pontas para detectar edições reais."""
    return "\n".join(linha.rstrip() for linha in texto.strip().splitlines())


def aplicar_patch_pdf_original(payload: ExportPdfRequest) -> bytes:
    """
    Aplica Patching In-Place diretamente no PDF original usando PyMuPDF:
    - Blocos não modificados permanecem 100% intocados (mesma fonte, cor, layout e paginação).
    - Blocos editados recebem redaction limpa (preservando imagens) e reinserção via
      `insert_htmlbox` com a mesma família tipográfica, tamanho, cor e shrink-to-fit automático.
    """
    assert payload.original_pdf_base64 is not None
    pdf_bytes = base64.b64decode(payload.original_pdf_base64)
    doc = fitz.open(stream=pdf_bytes, filetype="pdf")

    blocos_editados = _extrair_blocos_editados(payload.markdown)
    md_parser = MarkdownIt("commonmark", {"breaks": True, "html": False}).enable("table")

    # Agrupa somente os blocos que realmente foram modificados por página
    alteracoes_por_pagina: dict[int, list[tuple[BlocoLayout, str]]] = {}
    for bloco in payload.blocks:
        novo_md = blocos_editados.get(bloco.id, "")
        if _normalizar_comparacao(novo_md) != _normalizar_comparacao(bloco.original_markdown):
            alteracoes_por_pagina.setdefault(bloco.page, []).append((bloco, novo_md))

    # Aplica redaction + reinserção apenas nas páginas alteradas
    for numero_pagina, lista_alteracoes in alteracoes_por_pagina.items():
        if numero_pagina < 1 or numero_pagina > len(doc):
            continue
        pagina = doc[numero_pagina - 1]

        # 1. Marca redactions brancas em todos os blocos alterados da página
        retangulos: list[tuple[BlocoLayout, str, fitz.Rect]] = []
        for bloco, novo_md in lista_alteracoes:
            x0, y0, x1, y1 = bloco.bbox
            # Pequena folga vertical para limpar descendentes sem invadir outros blocos
            rect_redact = fitz.Rect(max(0, x0 - 1.0), max(0, y0 - 1.0), x1 + 2.0, y1 + 1.5)
            pagina.add_redact_annot(rect_redact, fill=(1, 1, 1))
            retangulos.append((bloco, novo_md, rect_redact))

        # Aplica redaction SEM apagar imagens subjacentes
        pagina.apply_redactions(images=fitz.PDF_REDACT_IMAGE_NONE)

        # 2. Reinsere apenas os blocos que continuam com texto
        for bloco, novo_md, rect_base in retangulos:
            if not novo_md.strip():
                continue

            html_bloco = md_parser.render(novo_md)
            css_bloco = f"""
            * {{
                font-family: {bloco.font_family};
                font-size: {bloco.font_size}pt;
                color: {bloco.color};
                line-height: 1.32;
                margin: 0;
                padding: 0;
            }}
            p {{ text-align: {bloco.align}; margin-bottom: 3pt; }}
            h1, h2, h3 {{ font-size: {bloco.font_size}pt; font-weight: bold; color: {bloco.color}; }}
            ul, ol {{ padding-left: 14pt; }}
            li {{ margin-bottom: 2pt; }}
            """

            # Caixa com pequena margem extra à direita/baixo para acomodar textos levemente maiores
            rect_insert = fitz.Rect(
                rect_base.x0,
                rect_base.y0,
                min(pagina.rect.width - 20.0, rect_base.x1 + 6.0),
                min(pagina.rect.height - 20.0, rect_base.y1 + 6.0),
            )
            pagina.insert_htmlbox(rect_insert, html_bloco, css=css_bloco, scale_low=0.6)

    saida = doc.tobytes(garbage=3, deflate=True)
    doc.close()
    return saida


def gerar_pdf_de_markdown(payload: ExportPdfRequest) -> bytes:
    """
    Ponto de entrada da exportação:
    - Usa Patching In-Place (100% fiel à diagramação) sempre que o PDF original e os
      blocos mapeados forem enviados.
    - Caso contrário, gera um PDF limpo via WeasyPrint.
    """
    if payload.original_pdf_base64 and payload.blocks:
        return aplicar_patch_pdf_original(payload)

    md_parser = MarkdownIt("commonmark", {"breaks": True, "html": False}).enable("table")
    markdown_limpo = REGEX_MARCADOR_BLOCO.sub("", payload.markdown)
    html_corpo = md_parser.render(markdown_limpo)

    mapa_assets = {
        a.id: f"data:{a.mime_type};base64,{a.data_base64}" for a in payload.assets
    }

    html_corpo = re.sub(
        r"asset://([a-zA-Z0-9_-]+)",
        lambda m: mapa_assets.get(m.group(1), ""),
        html_corpo,
    )

    margem = payload.options.margin_mm
    tamanho = payload.options.page_size

    html_completo = f"""<!doctype html>
<html lang="pt-BR">
<head>
  <meta charset="utf-8" />
  <style>
    @page {{ size: {tamanho}; margin: {margem}mm; }}
    body {{ font-family: DejaVu Sans, sans-serif; color: #1e293b; font-size: 11pt; line-height: 1.6; }}
    h1 {{ font-size: 18pt; color: #0f172a; margin-bottom: 10pt; }}
    h2 {{ font-size: 13pt; color: #0f172a; margin-top: 14pt; margin-bottom: 6pt; }}
    table {{ width: 100%; border-collapse: collapse; margin: 10pt 0; }}
    th, td {{ border: 1px solid #cbd5e1; padding: 6pt 8pt; text-align: left; }}
    th {{ background-color: #f8fafc; }}
    img {{ max-width: 100%; max-height: 150mm; height: auto; margin: 8pt auto; display: block; }}
  </style>
</head>
<body>
  {html_corpo}
</body>
</html>"""

    return HTML(string=html_completo).write_pdf()
