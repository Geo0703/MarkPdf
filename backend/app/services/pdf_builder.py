import re
from markdown_it import MarkdownIt
from weasyprint import HTML
from app.schemas.pdf_schemas import ExportPdfRequest


def gerar_pdf_de_markdown(payload: ExportPdfRequest) -> bytes:
    """
    Converte o Markdown editado + assets de imagem em HTML estilizado A4
    e gera os bytes do PDF final utilizando WeasyPrint.
    """
    md_parser = MarkdownIt("commonmark", {"breaks": True, "html": False}).enable("table")
    html_corpo = md_parser.render(payload.markdown)

    # Substitui referências asset://img-N pelas Data URIs correspondentes
    mapa_assets = {
        a.id: f"data:{a.mime_type};base64,{a.data_base64}" for a in payload.assets
    }

    def substituir_asset(match: re.Match[str]) -> str:
        asset_id = match.group(1)
        return mapa_assets.get(asset_id, "")

    html_corpo = re.sub(r"asset://([a-zA-Z0-9_-]+)", substituir_asset, html_corpo)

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
    img {{ max-width: 100%; height: auto; margin: 8pt 0; }}
  </style>
</head>
<body>
  {html_corpo}
</body>
</html>"""

    return HTML(string=html_completo).write_pdf()
