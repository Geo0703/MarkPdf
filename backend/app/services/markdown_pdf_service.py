import html as html_lib
import ipaddress
from pathlib import Path
import re
import socket
from urllib.parse import urlparse
from markdown_it import MarkdownIt
from weasyprint import HTML, default_url_fetcher
from app.schemas.pdf_schemas import MarkdownToPdfRequest

# Limite máximo de payload Markdown em bytes (2 MB — RN-02.2)
LIMITE_MARKDOWN_BYTES = 2 * 1024 * 1024

DIRETORIO_TEMAS = Path(__file__).resolve().parent.parent / "templates" / "themes"

# Metadados dos 5 temas visuais oficiais do MarkPDF (RF-02)
TEMAS_DISPONIVEIS: list[dict[str, str]] = [
    {
        "id": "corporativo",
        "nome": "Corporativo",
        "descricao": "Azul marinho institucional com hierarquia executiva e tabelas sóbrias.",
    },
    {
        "id": "academico",
        "nome": "Acadêmico",
        "descricao": "Tipografia serifada formal, citações recuadas e tabelas científicas.",
    },
    {
        "id": "curriculo",
        "nome": "Currículo",
        "descricao": "Layout enxuto com barra azul de destaque e alta legibilidade.",
    },
    {
        "id": "tecnico",
        "nome": "Técnico",
        "descricao": "Blocos de código destacados, ideal para RFCs e documentação de engenharia.",
    },
    {
        "id": "minimalista",
        "nome": "Minimalista",
        "descricao": "Estética editorial limpa, respirada e de alto contraste.",
    },
]

# Padrões auxiliares para checklists GFM e tarjas LGPD
REGEX_CHECKLIST_MARCADO = re.compile(r"<li>\s*\[[xX]\]\s*")
REGEX_CHECKLIST_ABERTO = re.compile(r"<li>\s*\[\s\]\s*")
REGEX_TARJA_LGPD = re.compile(r"\|\|(.+?)\|\|", re.DOTALL)
REGEX_COMENTARIO_BLOCO = re.compile(r"<!--\s*block:[a-zA-Z0-9_-]+\s*-->\s*")

HOSTS_BLOQUEADOS = {
    "localhost",
    "127.0.0.1",
    "::1",
    "0.0.0.0",
    "169.254.169.254",
    "metadata.google.internal",
}


def _host_eh_privado_ou_local(hostname: str) -> bool:
    """Verifica se o host aponta para loopback, link-local, metadata cloud ou rede privada."""
    host_limpo = hostname.strip().lower().rstrip(".")
    if not host_limpo or host_limpo in HOSTS_BLOQUEADOS or host_limpo.endswith(".local"):
        return True

    try:
        ip = ipaddress.ip_address(host_limpo)
        return (
            ip.is_private
            or ip.is_loopback
            or ip.is_link_local
            or ip.is_reserved
            or ip.is_multicast
        )
    except ValueError:
        pass

    try:
        infos = socket.getaddrinfo(host_limpo, None)
        for info in infos:
            ip_str = info[4][0]
            ip = ipaddress.ip_address(ip_str)
            if (
                ip.is_private
                or ip.is_loopback
                or ip.is_link_local
                or ip.is_reserved
                or ip.is_multicast
            ):
                return True
    except OSError:
        # Se não resolveu DNS, bloqueia preventivamente
        return True

    return False


def url_fetcher_seguro(url: str, *args, **kwargs):
    """
    Fetcher restrito para o WeasyPrint (RN-02.1):
    - Permite `data:` (ex.: imagens embutidas em Base64).
    - Bloqueia `file://`, esquemas não-HTTP e qualquer destino local/privado para evitar SSRF.
    """
    parsed = urlparse(url)
    esquema = parsed.scheme.lower()

    if esquema == "data":
        return default_url_fetcher(url, *args, **kwargs)

    if esquema not in ("http", "https"):
        raise ValueError(f"Esquema de URL bloqueado por segurança: {esquema or 'desconhecido'}")

    hostname = parsed.hostname or ""
    if _host_eh_privado_ou_local(hostname):
        raise ValueError(f"Acesso a host local ou privado bloqueado (anti-SSRF): {hostname}")

    return default_url_fetcher(url, *args, **kwargs)


def _carregar_css_tema(theme: str) -> str:
    """Carrega a folha de estilo CSS correspondente ao tema solicitado."""
    caminho = DIRETORIO_TEMAS / f"{theme}.css"
    if not caminho.exists():
        caminho = DIRETORIO_TEMAS / "corporativo.css"
    return caminho.read_text(encoding="utf-8")


def _substituir_tarjas_lgpd_markdown(markdown: str) -> str:
    """
    Substitui trechos marcados com `||texto sensível||` por blocos sólidos sem expor
    o texto original na camada de texto do PDF (RN-08.1).
    """
    def _mascarar(match: re.Match[str]) -> str:
        comprimento = max(4, min(24, len(match.group(1).strip())))
        return f"MARKPDF_TARJA_{comprimento}_FIM"

    return REGEX_TARJA_LGPD.sub(_mascarar, markdown)


def _restaurar_html_tarjas(html_corpo: str) -> str:
    """Converte marcadores temporários de tarja em spans pretos sólidos sem o texto original."""
    def _span_tarja(match: re.Match[str]) -> str:
        largura_em = max(3.0, min(14.0, int(match.group(1)) * 0.55))
        return (
            f'<span class="markpdf-tarja" '
            f'style="display:inline-block;background:#000000;color:#000000;'
            f'width:{largura_em:.1f}em;height:0.95em;vertical-align:middle;'
            f'border-radius:1px;">&nbsp;</span>'
        )

    return re.sub(r"MARKPDF_TARJA_(\d+)_FIM", _span_tarja, html_corpo)


def gerar_pdf_de_markdown_tematizado(payload: MarkdownToPdfRequest) -> bytes:
    """
    Converte Markdown GFM em PDF formatado via WeasyPrint aplicando um dos 5 temas visuais
    (corporativo, academico, curriculo, tecnico, minimalista), com proteção anti-XSS/SSRF,
    numeração `Página X de Y`, tarjas LGPD definitivas, overlays e criptografia AES-256.
    """
    tamanho_bytes = len(payload.markdown.encode("utf-8"))
    if tamanho_bytes > LIMITE_MARKDOWN_BYTES:
        raise ValueError("MARKDOWN_TOO_LARGE")

    # Sanitização: html=False escapa qualquer HTML bruto embutido no Markdown (RN-02.1)
    md_parser = (
        MarkdownIt("commonmark", {"breaks": True, "html": False})
        .enable("table")
        .enable("strikethrough")
    )

    markdown_limpo = REGEX_COMENTARIO_BLOCO.sub("", payload.markdown)
    markdown_tarjado = _substituir_tarjas_lgpd_markdown(markdown_limpo)
    html_corpo = md_parser.render(markdown_tarjado)
    html_corpo = _restaurar_html_tarjas(html_corpo)

    # Suporte visual limpo a checklists GFM (- [x] e - [ ])
    html_corpo = REGEX_CHECKLIST_MARCADO.sub(
        '<li class="task-item"><span class="task-box task-box--checked">&#9745;</span> ',
        html_corpo,
    )
    html_corpo = REGEX_CHECKLIST_ABERTO.sub(
        '<li class="task-item"><span class="task-box">&#9744;</span> ',
        html_corpo,
    )

    css_tema = _carregar_css_tema(payload.theme)
    regra_cabecalho = ""
    if payload.header_text and payload.header_text.strip():
        texto_cabecalho_seguro = html_lib.escape(payload.header_text.strip()).replace('"', '\\"')
        regra_cabecalho = f"""
        @top-left {{
            content: "{texto_cabecalho_seguro}";
            font-size: 8.5pt;
            color: #64748b;
            font-family: "DejaVu Sans", sans-serif;
        }}
        """

    regra_rodape = ""
    if payload.footer_page_numbers:
        regra_rodape = """
        @bottom-right {
            content: "Página " counter(page) " de " counter(pages);
            font-size: 8.5pt;
            color: #64748b;
            font-family: "DejaVu Sans", sans-serif;
        }
        """

    html_completo = f"""<!doctype html>
<html lang="pt-BR">
<head>
<meta charset="utf-8" />
<style>
  @page {{
    size: {payload.page_size};
    margin: {payload.margin_mm}mm;
    {regra_cabecalho}
    {regra_rodape}
  }}
  img {{
    max-width: 100%;
    max-height: 150mm;
    height: auto;
    margin: 8pt auto;
    display: block;
  }}
  li.task-item {{
    list-style: none;
    margin-left: -14pt;
  }}
  .task-box {{
    font-weight: 700;
    margin-right: 4pt;
    color: #475569;
  }}
  .task-box--checked {{
    color: #15803d;
  }}
  {css_tema}
</style>
</head>
<body>
  {html_corpo}
</body>
</html>"""

    pdf_bytes = HTML(string=html_completo, url_fetcher=url_fetcher_seguro).write_pdf()

    # Aplica pós-processamento (overlays RF-06 e criptografia AES-256 RF-08) se solicitado
    if payload.overlays or (not payload.preview and payload.security):
        from app.services.pdf_builder import finalizar_pdf_com_overlays_e_seguranca

        pdf_bytes = finalizar_pdf_com_overlays_e_seguranca(
            pdf_bytes=pdf_bytes,
            overlays=payload.overlays,
            security=None if payload.preview else payload.security,
            preview=payload.preview,
        )

    return pdf_bytes
