import base64
from dataclasses import dataclass
import re
import fitz  # PyMuPDF
from markdown_it import MarkdownIt
from weasyprint import HTML
from app.schemas.pdf_schemas import BlocoLayout, ExportPdfRequest, OverlayItem, SecurityOptions

REGEX_MARCADOR_BLOCO = re.compile(r"<!--\s*block:([a-zA-Z0-9_-]+)\s*-->")
REGEX_IMAGEM_ASSET = re.compile(r"!\[[^\]]*\]\(asset://[^)]+\)")
REGEX_ITEM_NUMERADO_NAO_UM = re.compile(r"^(\s*)([2-9]|\d{2,})\.\s+", re.MULTILINE)
REGEX_INICIO_ESTRUTURAL = re.compile(r"^\s*(#{1,6}\s|[-*+•]\s|\d+[\.\)]\s|[a-zA-Z]\)\s)")
REGEX_TARJA_LGPD = re.compile(r"\|\|(.+?)\|\|", re.DOTALL)
LIMITE_OVERLAY_BYTES = 2 * 1024 * 1024  # 2 MB por overlay (RN-06.2)

# Folgas e limites padrão usados no motor de reflow dinâmico e paginação automática
FOLGA_ALTURA_BLOCO = 3.0
GAP_MINIMO_COLISAO = 3.0
MARGEM_LATERAL_MINIMA = 20.0
MARGEM_SUPERIOR_CONTINUACAO = 48.0
MARGEM_INFERIOR_PAGINA_UNICA = 36.0
PROPORCAO_LIMITE_INFERIOR_MULTIPAGINA = 0.92


@dataclass
class LinhaDivisoria:
    """Representa uma linha divisória horizontal vetorial detectada na página."""
    x0: float
    y0: float
    x1: float
    y1: float
    cor: tuple[float, float, float]
    espessura: float


@dataclass
class MarcadorVetorial:
    """Representa um marcador de lista vetorial (ex.: círculo/quadrado de `<ul><li>`) na página."""
    x0: float
    y0: float
    x1: float
    y1: float
    cor: tuple[float, float, float]


@dataclass
class CaixaDestaque:
    """Representa uma caixa sombreada / callout card que envolve um ou mais blocos de texto."""
    x0: float
    y0: float
    x1: float
    y1: float
    cor_fundo: tuple[float, float, float]
    borda_esq_x0: float | None = None
    borda_esq_x1: float | None = None
    cor_borda_esq: tuple[float, float, float] | None = None
    indices_blocos: list[int] | None = None
    pad_top: float = 8.0
    pad_bottom: float = 8.0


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
        trecho_sem_imgs = REGEX_IMAGEM_ASSET.sub("", trecho).strip()
        blocos_editados[block_id] = trecho_sem_imgs

    return blocos_editados


def _normalizar_comparacao(texto: str) -> str:
    """Normaliza quebras de linha e espaços nas pontas para detectar edições reais."""
    return "\n".join(linha.rstrip() for linha in texto.strip().splitlines())


def _preservar_numeracao_lista_isolada(markdown_bloco: str) -> str:
    """
    O motor HTML do PyMuPDF (`insert_htmlbox`) ignora `<ol start="N">` e reinicia
    qualquer lista ordenada em `1.`. Quando um bloco isolado começa em `2.`, `3.`, etc.,
    escapamos o ponto (`2\\. `) para preservar exatamente a numeração original.
    """
    linhas = markdown_bloco.splitlines()
    if not linhas:
        return markdown_bloco
    if REGEX_ITEM_NUMERADO_NAO_UM.match(linhas[0]):
        return REGEX_ITEM_NUMERADO_NAO_UM.sub(r"\1\2\. ", markdown_bloco)
    return markdown_bloco


def _possui_tarja_lgpd(markdown_bloco: str) -> bool:
    """Verifica se o bloco contém ao menos um trecho marcado com `||texto sensível||`."""
    return bool(REGEX_TARJA_LGPD.search(markdown_bloco))


def _aplicar_tarjas_lgpd_em_markdown(markdown_bloco: str) -> str:
    """
    Substitui cada `||dado sensível||` por um placeholder neutro antes de renderizar
    o HTML, garantindo que o texto censurado NUNCA seja reinserido na camada de texto
    do PDF exportado (RN-08.1).
    """
    def _mascarar(match: re.Match[str]) -> str:
        comprimento = max(4, min(28, len(match.group(1).strip())))
        return f"MARKPDFTARJA{comprimento}FIM"

    return REGEX_TARJA_LGPD.sub(_mascarar, markdown_bloco)


def _substituir_placeholders_tarja_html(html_renderizado: str) -> str:
    """Converte placeholders temporários de tarja em blocos pretos sólidos (sem texto sensível)."""
    def _criar_tarja(match: re.Match[str]) -> str:
        largura_chars = max(4, min(28, int(match.group(1))))
        espacos = "&nbsp;" * max(4, largura_chars // 2)
        return (
            '<span style="background-color:#000000;color:#000000;'
            'padding:0 2pt;">' + espacos + "</span>"
        )

    return re.sub(r"MARKPDFTARJA(\d+)FIM", _criar_tarja, html_renderizado)


def _renderizar_markdown_bloco(md_parser: MarkdownIt, markdown_bloco: str) -> str:
    """Converte o Markdown de um bloco para HTML preservando numeração isolada e tarjas LGPD."""
    tratado = _aplicar_tarjas_lgpd_em_markdown(_preservar_numeracao_lista_isolada(markdown_bloco))
    html_out = md_parser.render(tratado)
    return _substituir_placeholders_tarja_html(html_out)


def _montar_css_bloco(bloco: BlocoLayout) -> str:
    """
    Gera o CSS tipográfico fiel ao bloco original (sem ligaduras problemáticas).
    Zera explicitamente `margin` e `padding` em seletores de elemento (`html, body, p...`)
    porque o MuPDF Story aplica `body { margin: 8pt }` no User-Agent CSS com maior
    especificidade do que o seletor universal `*`, o que inflava cada bloco em ~16–20pt.
    """
    return f"""
    html, body, p, div, h1, h2, h3, ul, ol, li {{
        margin: 0;
        padding: 0;
        font-family: {bloco.font_family};
        font-size: {bloco.font_size}pt;
        color: {bloco.color};
        line-height: 1.2;
        font-variant-ligatures: none;
    }}
    p {{ text-align: {bloco.align}; }}
    p + p {{ margin-top: 4pt; }}
    h1, h2, h3 {{ font-weight: bold; }}
    ul, ol {{ padding-left: 14pt; }}
    li {{ margin-bottom: 1pt; }}
    table {{ width: 100%; border-collapse: collapse; margin: 2pt 0; }}
    th, td {{ border: 0.6pt solid #94a3b8; padding: 3pt 5pt; text-align: left; }}
    th {{ background-color: #f1f5f9; font-weight: bold; }}
    """


def _retangulo_seguro(x0: float, y0: float, x1: float, y1: float) -> fitz.Rect:
    """Garante um `fitz.Rect` válido e não-invertido antes de enviar ao PyMuPDF."""
    x1_valido = max(x0 + 24.0, x1)
    y1_valido = max(y0 + 12.0, y1)
    return fitz.Rect(x0, y0, x1_valido, y1_valido)


def _inserir_html_seguro(pagina: fitz.Page, rect: fitz.Rect, html: str, css: str) -> None:
    """
    Insere HTML em escala real (`scale_low=0.95`). Se houver micro-diferença métrica
    que impeça o encaixe (`spare < 0`), aplica fallback suave com `scale_low=0.6` para
    nunca perder conteúdo.
    """
    spare, _ = pagina.insert_htmlbox(rect, html, css=css, scale_low=0.95)
    if spare < 0:
        pagina.insert_htmlbox(rect, html, css=css, scale_low=0.6)


def _medir_altura_html(html: str, css: str, largura: float, font_size: float = 11.0) -> float:
    """
    Mede a altura real (em pontos PDF) necessária para renderizar o HTML em escala 100%,
    usando `fitz.Story` sobre uma caixa virtual alta, sem truncar nem encolher a fonte.
    Nota: `Story.place()` retorna `(more, rect_like)` onde `rect_like` pode ser uma tupla
    `(x0, y0, x1, y1)`, portanto convertemos explicitamente para `fitz.Rect`.
    """
    if not html.strip():
        return 0.0

    largura_segura = max(24.0, largura)
    try:
        story = fitz.Story(html=html, user_css=css)
        _, filled = story.place(fitz.Rect(0.0, 0.0, largura_segura, 30000.0))
        rect_preenchido = fitz.Rect(filled)
        if rect_preenchido.is_empty or rect_preenchido.is_infinite:
            return 0.0
        return max(0.0, float(rect_preenchido.y1 - rect_preenchido.y0))
    except Exception:
        texto_plano = re.sub(r"<[^>]+>", " ", html).strip()
        chars_por_linha = max(12.0, largura_segura / max(4.5, font_size * 0.55))
        linhas_estimadas = max(1, int(len(texto_plano) / chars_por_linha) + 1)
        return float(linhas_estimadas * font_size * 1.25)


def _obter_faixas_imagens_pagina(pagina: fitz.Page) -> list[tuple[float, float]]:
    """
    Retorna as faixas verticais `(y0, y1)` ocupadas por imagens embutidas na página,
    ordenadas de cima para baixo, para que o reflow nunca desenhe texto sobre imagens.
    """
    faixas: list[tuple[float, float]] = []
    try:
        for info in pagina.get_image_info(xrefs=False):
            bbox = info.get("bbox")
            if bbox and len(bbox) >= 4:
                y0, y1 = float(bbox[1]), float(bbox[3])
                if y1 - y0 >= 12.0:
                    faixas.append((y0, y1))
    except Exception:
        return []
    faixas.sort(key=lambda faixa: faixa[0])
    return faixas


def _extrair_linhas_divisorias_horizontais(pagina: fitz.Page) -> list[LinhaDivisoria]:
    """
    Detecta linhas divisórias horizontais finas (`page.get_drawings()`, altura <= 4pt e
    largura >= 35% da página) — cobrindo tanto traços (`stroke`) quanto bordas preenchidas
    (`fill`, comuns em PDFs gerados por WeasyPrint, Word e Google Docs).
    """
    largura_pagina = float(pagina.rect.width)
    largura_minima = largura_pagina * 0.35
    linhas: list[LinhaDivisoria] = []

    try:
        for desenho in pagina.get_drawings():
            rect_raw = desenho.get("rect")
            if rect_raw is None:
                continue
            rect = fitz.Rect(rect_raw)
            if rect.width < largura_minima or rect.height > 4.0:
                continue

            cor_raw = desenho.get("color") or desenho.get("fill")
            if not cor_raw or len(cor_raw) < 3:
                cor = (0.15, 0.2, 0.3)
            else:
                cor = (float(cor_raw[0]), float(cor_raw[1]), float(cor_raw[2]))
                # Ignora linhas puramente brancas (fundos ou redactions anteriores)
                if cor[0] > 0.96 and cor[1] > 0.96 and cor[2] > 0.96:
                    continue

            largura_traco = desenho.get("width")
            espessura = float(largura_traco) if largura_traco else float(rect.height)
            espessura = min(max(0.6, espessura), 3.0)

            linhas.append(
                LinhaDivisoria(
                    x0=float(rect.x0),
                    y0=float(rect.y0),
                    x1=float(rect.x1),
                    y1=float(rect.y1),
                    cor=cor,
                    espessura=espessura,
                )
            )
    except Exception:
        return []

    linhas.sort(key=lambda item: item.y0)
    return linhas


def _mapear_divisorias_por_bloco(
    blocos_pagina: list[BlocoLayout],
    linhas_divisorias: list[LinhaDivisoria],
) -> dict[int, tuple[LinhaDivisoria, float]]:
    """
    Associa cada linha divisória horizontal ao bloco imediatamente acima dela (até 14pt
    abaixo do `bbox[3]` original), guardando o espaçamento original `(linha, gap_linha)`.
    """
    mapa: dict[int, tuple[LinhaDivisoria, float]] = {}
    usadas: set[int] = set()

    for idx_bloco, bloco in enumerate(blocos_pagina):
        y1_bloco = float(bloco.bbox[3])
        proximo_y0 = (
            float(blocos_pagina[idx_bloco + 1].bbox[1])
            if idx_bloco + 1 < len(blocos_pagina)
            else float("inf")
        )
        for idx_linha, linha in enumerate(linhas_divisorias):
            if idx_linha in usadas:
                continue
            if (
                y1_bloco - 2.0 <= linha.y0 <= y1_bloco + 14.0
                and linha.y0 < proximo_y0 - 1.0
            ):
                gap_linha = max(2.0, linha.y0 - y1_bloco)
                mapa[idx_bloco] = (linha, gap_linha)
                usadas.add(idx_linha)
                break

    return mapa


def _extrair_marcadores_vetoriais(pagina: fitz.Page) -> list[MarcadorVetorial]:
    """
    Detecta pequenos marcadores vetoriais de lista (`<ul><li>`, como discos/quadrados
    preenchidos de 1.5pt a 10pt desenhados por Chromium, WeasyPrint, Word ou Google Docs).
    """
    marcadores: list[MarcadorVetorial] = []
    try:
        for desenho in pagina.get_drawings():
            rect_raw = desenho.get("rect")
            if rect_raw is None:
                continue
            rect = fitz.Rect(rect_raw)
            if not (1.5 <= rect.width <= 10.0 and 1.5 <= rect.height <= 10.0):
                continue
            if abs(rect.width - rect.height) > 3.0:
                continue

            cor_raw = desenho.get("fill") or desenho.get("color")
            if not cor_raw or len(cor_raw) < 3:
                continue
            cor = (float(cor_raw[0]), float(cor_raw[1]), float(cor_raw[2]))
            if cor[0] > 0.96 and cor[1] > 0.96 and cor[2] > 0.96:
                continue

            marcadores.append(
                MarcadorVetorial(
                    x0=float(rect.x0),
                    y0=float(rect.y0),
                    x1=float(rect.x1),
                    y1=float(rect.y1),
                    cor=cor,
                )
            )
    except Exception:
        return []

    marcadores.sort(key=lambda item: (item.y0, item.x0))
    return marcadores


def _mapear_marcadores_por_bloco(
    blocos_pagina: list[BlocoLayout],
    marcadores: list[MarcadorVetorial],
) -> dict[int, tuple[MarcadorVetorial, float]]:
    """
    Associa cada marcador vetorial ao bloco de texto imediatamente à sua direita na
    primeira linha, guardando `(marcador, offset_y_centro)` em relação ao topo do bloco.
    """
    mapa: dict[int, tuple[MarcadorVetorial, float]] = {}
    usados: set[int] = set()

    for idx_bloco, bloco in enumerate(blocos_pagina):
        x0_bloco = float(bloco.bbox[0])
        y0_bloco = float(bloco.bbox[1])
        limite_primeira_linha = y0_bloco + max(float(bloco.font_size) * 1.6, 18.0)

        for idx_marc, marc in enumerate(marcadores):
            if idx_marc in usados:
                continue
            centro_y = (marc.y0 + marc.y1) / 2.0
            a_esquerda = (x0_bloco - 28.0) <= marc.x0 and marc.x1 <= (x0_bloco + 4.0)
            na_primeira_linha = (y0_bloco - 2.0) <= centro_y <= limite_primeira_linha
            if a_esquerda and na_primeira_linha:
                offset_y = max(2.0, centro_y - y0_bloco)
                mapa[idx_bloco] = (marc, offset_y)
                usados.add(idx_marc)
                break

    return mapa


def _extrair_caixas_destaque(pagina: fitz.Page) -> list[CaixaDestaque]:
    """
    Detecta caixas sombreadas / cards de destaque (`page.get_drawings()`, retângulos
    preenchidos não-brancos com largura >= 35% da página e altura entre 24pt e 55% da
    página) e associa eventuais barras verticais de acento na borda esquerda.
    """
    largura_pagina = float(pagina.rect.width)
    altura_pagina = float(pagina.rect.height)
    desenhos = []
    try:
        desenhos = pagina.get_drawings()
    except Exception:
        return []

    caixas: list[CaixaDestaque] = []
    barras_verticais: list[tuple[fitz.Rect, tuple[float, float, float]]] = []

    for desenho in desenhos:
        rect_raw = desenho.get("rect")
        if rect_raw is None:
            continue
        rect = fitz.Rect(rect_raw)
        cor_fill = desenho.get("fill")
        cor_stroke = desenho.get("color")

        if cor_fill and len(cor_fill) >= 3:
            cor = (float(cor_fill[0]), float(cor_fill[1]), float(cor_fill[2]))
            eh_branco = min(cor) >= 0.985
            if (
                not eh_branco
                and rect.width >= largura_pagina * 0.35
                and 24.0 <= rect.height <= altura_pagina * 0.55
            ):
                caixas.append(
                    CaixaDestaque(
                        x0=float(rect.x0),
                        y0=float(rect.y0),
                        x1=float(rect.x1),
                        y1=float(rect.y1),
                        cor_fundo=cor,
                    )
                )
                continue

        cor_barra = cor_fill or cor_stroke
        if (
            cor_barra
            and len(cor_barra) >= 3
            and rect.width <= 10.0
            and 20.0 <= rect.height <= altura_pagina * 0.55
        ):
            cor_b = (float(cor_barra[0]), float(cor_barra[1]), float(cor_barra[2]))
            if min(cor_b) < 0.96:
                barras_verticais.append((rect, cor_b))

    # Associa barra vertical de acento à esquerda de cada caixa sombreada (ex.: callout cards)
    for caixa in caixas:
        altura_caixa = caixa.y1 - caixa.y0
        for rect_b, cor_b in barras_verticais:
            perto_esq = (caixa.x0 - 8.0) <= rect_b.x0 <= (caixa.x0 + 8.0)
            mesma_faixa_y = (
                abs(rect_b.y0 - caixa.y0) <= 6.0
                and rect_b.height >= altura_caixa * 0.75
            )
            if perto_esq and mesma_faixa_y:
                caixa.borda_esq_x0 = float(rect_b.x0)
                caixa.borda_esq_x1 = max(float(rect_b.x1), float(rect_b.x0) + 2.5)
                caixa.cor_borda_esq = cor_b
                break

    caixas.sort(key=lambda c: c.y0)
    return caixas


def _mapear_caixas_por_bloco(
    blocos_pagina: list[BlocoLayout],
    caixas: list[CaixaDestaque],
) -> tuple[dict[int, CaixaDestaque], list[CaixaDestaque]]:
    """
    Associa cada caixa sombreada aos blocos de texto contidos em seu interior,
    calculando os paddings superior e inferior originais.
    """
    bloco_para_caixa: dict[int, CaixaDestaque] = {}
    caixas_validas: list[CaixaDestaque] = []

    for caixa in caixas:
        internos: list[int] = []
        for idx, bloco in enumerate(blocos_pagina):
            if idx in bloco_para_caixa:
                continue
            bx0, by0, bx1, by1 = [float(v) for v in bloco.bbox[:4]]
            if (
                bx0 >= caixa.x0 - 4.0
                and bx1 <= caixa.x1 + 8.0
                and by0 >= caixa.y0 - 4.0
                and by1 <= caixa.y1 + 4.0
            ):
                internos.append(idx)

        if internos:
            caixa.indices_blocos = internos
            primeiro_y0 = min(float(blocos_pagina[i].bbox[1]) for i in internos)
            ultimo_y1 = max(float(blocos_pagina[i].bbox[3]) for i in internos)
            caixa.pad_top = max(4.0, primeiro_y0 - caixa.y0)
            caixa.pad_bottom = max(4.0, caixa.y1 - ultimo_y1)
            caixas_validas.append(caixa)
            for i in internos:
                bloco_para_caixa[i] = caixa

    return bloco_para_caixa, caixas_validas


def _eh_continuacao_paragrafo(
    bloco_atual: BlocoLayout,
    proximo_bloco: BlocoLayout,
    texto_atual: str,
    texto_proximo: str,
) -> bool:
    """
    Identifica se dois blocos consecutivos representam linhas adjacentes do mesmo
    parágrafo (mesma fonte, mesmo alinhamento esquerdo, pequeno espaço vertical e sem
    início de título ou item de lista), evitando partir um parágrafo ao redor de imagens.
    """
    if not texto_atual.strip() or not texto_proximo.strip():
        return False
    if REGEX_INICIO_ESTRUTURAL.match(texto_atual) or REGEX_INICIO_ESTRUTURAL.match(texto_proximo):
        return False
    if abs(float(bloco_atual.font_size) - float(proximo_bloco.font_size)) > 0.6:
        return False
    if abs(float(bloco_atual.bbox[0]) - float(proximo_bloco.bbox[0])) > 4.0:
        return False
    gap_orig = float(proximo_bloco.bbox[1]) - float(bloco_atual.bbox[3])
    return -1.0 <= gap_orig <= max(8.0, float(bloco_atual.font_size) * 0.85)


def _calcular_altura_unidade_paragrafo(
    idx_inicial: int,
    altura_bloco_inicial: float,
    blocos_pagina: list[BlocoLayout],
    conteudos_por_id: dict[str, str],
    largura_pagina: float,
    md_parser: MarkdownIt,
) -> float:
    """
    Soma a altura estimada de blocos consecutivos que pertencem ao mesmo parágrafo
    (até 4 blocos / 90pt) para evitar que a 1ª linha fique acima de uma imagem e a 2ª
    seja empurrada isoladamente para baixo dela.
    """
    altura_total = altura_bloco_inicial
    idx_atual = idx_inicial
    passos = 0

    while idx_atual + 1 < len(blocos_pagina) and passos < 3 and altura_total < 90.0:
        bloco_atual = blocos_pagina[idx_atual]
        proximo = blocos_pagina[idx_atual + 1]
        texto_atual = conteudos_por_id[bloco_atual.id]
        texto_proximo = conteudos_por_id[proximo.id]
        if not _eh_continuacao_paragrafo(bloco_atual, proximo, texto_atual, texto_proximo):
            break

        x0_p, x1_p = _largura_segura_bloco(proximo, largura_pagina, blocos_pagina)
        css_p = _montar_css_bloco(proximo)
        html_p = _renderizar_markdown_bloco(md_parser, texto_proximo.strip())
        altura_p = _medir_altura_html(html_p, css_p, x1_p - x0_p, proximo.font_size)
        altura_total += GAP_MINIMO_COLISAO + altura_p + FOLGA_ALTURA_BLOCO
        idx_atual += 1
        passos += 1

    return altura_total


def _ajustar_y_evitando_imagens(
    cursor_y: float,
    altura_caixa: float,
    faixas_imagens: list[tuple[float, float]],
) -> float:
    """Desloca `cursor_y` para baixo caso a caixa de texto colida com uma imagem na página."""
    y_atual = cursor_y
    for y0_img, y1_img in faixas_imagens:
        if y_atual + altura_caixa > y0_img - 4.0 and y_atual < y1_img + 4.0:
            y_atual = y1_img + 8.0
    return y_atual


def _largura_segura_bloco(
    bloco: BlocoLayout,
    largura_pagina: float,
    blocos_pagina: list[BlocoLayout] | None = None,
) -> tuple[float, float]:
    """
    Calcula `(x0, x1)` seguros dentro da largura útil da página.
    Quando não há outro bloco ao lado na mesma faixa vertical (layout de coluna única),
    permite expandir até a margem direita natural da página para evitar quebras estreitas
    artificiais ao alongar uma linha originalmente curta.
    """
    x0 = max(MARGEM_LATERAL_MINIMA, float(bloco.bbox[0]) - 1.0)
    x1_original = min(largura_pagina - MARGEM_LATERAL_MINIMA, float(bloco.bbox[2]) + 6.0)

    vizinho_direita: float | None = None
    if blocos_pagina:
        y0_b, y1_b = float(bloco.bbox[1]), float(bloco.bbox[3])
        for outro in blocos_pagina:
            if outro.id == bloco.id or len(outro.bbox) < 4:
                continue
            y0_o, y1_o = float(outro.bbox[1]), float(outro.bbox[3])
            sobrepoe_vertical = min(y1_b, y1_o) > max(y0_b, y0_o) - 4.0
            esta_a_direita = float(outro.bbox[0]) >= float(bloco.bbox[2]) - 2.0
            if sobrepoe_vertical and esta_a_direita:
                limite_vizinho = float(outro.bbox[0]) - 8.0
                if vizinho_direita is None or limite_vizinho < vizinho_direita:
                    vizinho_direita = limite_vizinho

    if vizinho_direita is not None:
        x1 = min(x1_original, vizinho_direita)
    else:
        maior_x1_pagina = max(
            (float(b.bbox[2]) for b in (blocos_pagina or []) if len(b.bbox) >= 4),
            default=x1_original,
        )
        margem_dir_estimada = max(MARGEM_LATERAL_MINIMA, min(x0, 72.0))
        x1 = min(
            largura_pagina - MARGEM_LATERAL_MINIMA,
            max(x1_original, maior_x1_pagina, largura_pagina - margem_dir_estimada),
        )

    return x0, max(x0 + 24.0, x1)


def _dividir_markdown_para_caber(
    markdown_bloco: str,
    css_bloco: str,
    largura: float,
    altura_disponivel: float,
    md_parser: MarkdownIt,
    font_size: float = 11.0,
) -> tuple[str, str]:
    """
    Divide um bloco Markdown muito longo em `(parte_que_cabe, restante)` para paginação
    automática sem truncamento. Primeiro tenta quebrar por parágrafos/linhas e, se uma
    única linha/parágrafo exceder a altura disponível, usa busca binária por palavras.
    """
    texto = markdown_bloco.strip()
    if not texto or altura_disponivel <= 12.0:
        return "", texto

    linhas = texto.splitlines()
    if len(linhas) > 1:
        melhor_idx = 0
        for idx in range(1, len(linhas) + 1):
            candidato = "\n".join(linhas[:idx]).strip()
            altura = _medir_altura_html(
                _renderizar_markdown_bloco(md_parser, candidato), css_bloco, largura, font_size
            )
            if altura + FOLGA_ALTURA_BLOCO <= altura_disponivel:
                melhor_idx = idx
            else:
                break

        if melhor_idx > 0:
            parte = "\n".join(linhas[:melhor_idx]).strip()
            restante = "\n".join(linhas[melhor_idx:]).strip()
            return parte, restante

    palavras = texto.split()
    if len(palavras) <= 1:
        return texto, ""

    esquerda, direita = 1, len(palavras)
    melhor = 0
    while esquerda <= direita:
        meio = (esquerda + direita) // 2
        candidato = " ".join(palavras[:meio])
        altura = _medir_altura_html(
            _renderizar_markdown_bloco(md_parser, candidato), css_bloco, largura, font_size
        )
        if altura + FOLGA_ALTURA_BLOCO <= altura_disponivel:
            melhor = meio
            esquerda = meio + 1
        else:
            direita = meio - 1

    if melhor == 0:
        return "", texto

    return " ".join(palavras[:melhor]).strip(), " ".join(palavras[melhor:]).strip()


def _calcular_limites_pagina(
    pagina: fitz.Page,
    blocos_pagina: list[BlocoLayout],
    total_paginas_original: int,
) -> tuple[float, float]:
    """
    Define a margem superior para páginas de continuação e o limite inferior seguro
    (preservando a faixa de rodapé em documentos multipágina).
    """
    altura_pagina = float(pagina.rect.height)
    if blocos_pagina:
        menor_y0 = min(float(b.bbox[1]) for b in blocos_pagina if len(b.bbox) >= 4)
        margem_superior = min(max(36.0, menor_y0), 72.0)
    else:
        margem_superior = MARGEM_SUPERIOR_CONTINUACAO

    if total_paginas_original > 1:
        limite_inferior = altura_pagina * PROPORCAO_LIMITE_INFERIOR_MULTIPAGINA
    else:
        limite_inferior = altura_pagina - MARGEM_INFERIOR_PAGINA_UNICA

    return margem_superior, max(margem_superior + 100.0, limite_inferior)


def _processar_pagina_com_reflow_cirurgico(
    doc: fitz.Document,
    indice_pagina: int,
    blocos_pagina: list[BlocoLayout],
    conteudos_por_id: dict[str, str],
    modificados_ids: set[str],
    total_paginas_original: int,
    md_parser: MarkdownIt,
) -> None:
    """
    Aplica Patching In-Place com Reflow Cirúrgico e Paginação Automática em uma página:
    - Blocos não editados que não sofrem colisão vertical permanecem 100% intocados.
    - Linhas divisórias horizontais e marcadores vetoriais de lista (`<ul><li>`) associados
      a blocos deslocados são apagados na posição antiga e redesenhados acompanhando o bloco.
    - Blocos em reflow desviam automaticamente de faixas ocupadas por imagens sem partir
      linhas adjacentes do mesmo parágrafo ao redor da imagem.
    - Quando o limite inferior da página é ultrapassado, cria páginas de continuação.
    """
    pagina_origem = doc[indice_pagina]
    largura_pagina = float(pagina_origem.rect.width)
    altura_pagina = float(pagina_origem.rect.height)
    margem_superior, limite_inferior = _calcular_limites_pagina(
        pagina_origem, blocos_pagina, total_paginas_original
    )
    altura_util_pagina = max(100.0, limite_inferior - margem_superior)
    faixas_imagens_origem = _obter_faixas_imagens_pagina(pagina_origem)
    linhas_divisorias = _extrair_linhas_divisorias_horizontais(pagina_origem)
    divisorias_por_bloco = _mapear_divisorias_por_bloco(blocos_pagina, linhas_divisorias)
    marcadores_vetoriais = _extrair_marcadores_vetoriais(pagina_origem)
    marcadores_por_bloco = _mapear_marcadores_por_bloco(blocos_pagina, marcadores_vetoriais)
    caixas_destaque = _extrair_caixas_destaque(pagina_origem)
    caixa_por_bloco, _ = _mapear_caixas_por_bloco(blocos_pagina, caixas_destaque)

    # Passo 1 (Simulação): identifica blocos afetados, divisórias, marcadores e caixas sombreadas
    indices_afetados: list[int] = []
    posicoes_y_iniciais: dict[int, float] = {}
    divisorias_a_mover: dict[int, tuple[LinhaDivisoria, float]] = {}
    marcadores_a_mover: dict[int, tuple[MarcadorVetorial, float]] = {}
    caixas_a_mover: dict[int, CaixaDestaque] = {}
    caixas_acionadas: set[int] = set()
    cursor_colisao_y = 0.0
    estourou_pagina = False

    for idx, bloco in enumerate(blocos_pagina):
        y0_orig = float(bloco.bbox[1])
        y1_orig = float(bloco.bbox[3])
        caixa_atual = caixa_por_bloco.get(idx)
        caixa_tem_modificado = bool(
            caixa_atual
            and caixa_atual.indices_blocos
            and any(blocos_pagina[i].id in modificados_ids for i in caixa_atual.indices_blocos)
        )
        eh_modificado = bloco.id in modificados_ids
        eh_empurrado = estourou_pagina or (cursor_colisao_y > 0.0 and y0_orig < cursor_colisao_y)
        eh_da_caixa_ativa = bool(caixa_atual and id(caixa_atual) in caixas_acionadas)

        if not eh_modificado and not eh_empurrado and not caixa_tem_modificado and not eh_da_caixa_ativa:
            continue

        if caixa_atual and caixa_atual.indices_blocos:
            caixas_acionadas.add(id(caixa_atual))
            caixas_a_mover[caixa_atual.indices_blocos[0]] = caixa_atual

        indices_afetados.append(idx)
        y0_novo = y0_orig if not eh_empurrado else max(y0_orig, cursor_colisao_y)
        posicoes_y_iniciais[idx] = y0_novo

        texto_bloco = conteudos_por_id[bloco.id].strip()
        if not texto_bloco:
            if idx in divisorias_por_bloco:
                divisorias_a_mover[idx] = divisorias_por_bloco[idx]
            if idx in marcadores_por_bloco:
                marcadores_a_mover[idx] = marcadores_por_bloco[idx]
            continue

        x0_seg, x1_seg = _largura_segura_bloco(bloco, largura_pagina, blocos_pagina)
        css_bloco = _montar_css_bloco(bloco)
        html_bloco = _renderizar_markdown_bloco(md_parser, texto_bloco)
        altura_real = _medir_altura_html(html_bloco, css_bloco, x1_seg - x0_seg, bloco.font_size)
        altura_caixa = altura_real + FOLGA_ALTURA_BLOCO

        extra_divisoria = 0.0
        if idx in divisorias_por_bloco:
            linha_div, gap_div = divisorias_por_bloco[idx]
            delta_y_previsto = (y0_novo + altura_real) - y1_orig
            if estourou_pagina or abs(y0_novo - y0_orig) > 1.5 or delta_y_previsto > 2.0:
                divisorias_a_mover[idx] = (linha_div, gap_div)
                extra_divisoria = gap_div + linha_div.espessura + 2.0

        if not estourou_pagina:
            altura_checagem_img = altura_caixa
            if faixas_imagens_origem:
                altura_checagem_img = _calcular_altura_unidade_paragrafo(
                    idx,
                    altura_caixa,
                    blocos_pagina,
                    conteudos_por_id,
                    largura_pagina,
                    md_parser,
                )
            y0_ajustado = _ajustar_y_evitando_imagens(
                y0_novo, altura_checagem_img, faixas_imagens_origem
            )
            posicoes_y_iniciais[idx] = y0_ajustado
            y1_novo = y0_ajustado + altura_real + extra_divisoria

            if idx in marcadores_por_bloco and abs(y0_ajustado - y0_orig) > 1.5:
                marcadores_a_mover[idx] = marcadores_por_bloco[idx]

            if y1_novo + FOLGA_ALTURA_BLOCO > limite_inferior:
                estourou_pagina = True
                if idx in divisorias_por_bloco:
                    divisorias_a_mover[idx] = divisorias_por_bloco[idx]
                if idx in marcadores_por_bloco:
                    marcadores_a_mover[idx] = marcadores_por_bloco[idx]
            else:
                extra_fundo_caixa = (
                    caixa_atual.pad_bottom
                    if (caixa_atual and caixa_atual.indices_blocos and idx == caixa_atual.indices_blocos[-1])
                    else 0.0
                )
                cursor_colisao_y = y1_novo + extra_fundo_caixa + GAP_MINIMO_COLISAO
        else:
            if idx in marcadores_por_bloco:
                marcadores_a_mover[idx] = marcadores_por_bloco[idx]

    if not indices_afetados:
        return

    # Passo 2a (Redaction de texto): apaga apenas os blocos de texto afetados sem tocar arte vetorial
    for idx in indices_afetados:
        bloco = blocos_pagina[idx]
        x0, y0, x1, y1 = bloco.bbox[:4]
        pagina_origem.add_redact_annot(
            _retangulo_seguro(max(0.0, x0 - 1.0), max(0.0, y0 - 1.0), x1 + 2.0, y1 + 1.0),
            fill=False,
        )
    pagina_origem.apply_redactions(
        images=fitz.PDF_REDACT_IMAGE_NONE,
        graphics=fitz.PDF_REDACT_LINE_ART_NONE,
    )

    # Passo 2b (Redaction vetorial cirúrgica): remove somente divisórias, marcadores de lista
    # e caixas sombreadas vinculadas a blocos deslocados/expandidos, sem apagar texto nem imagem.
    if divisorias_a_mover or marcadores_a_mover or caixas_a_mover:
        for caixa in caixas_a_mover.values():
            x0_red = min(caixa.x0, caixa.borda_esq_x0) if caixa.borda_esq_x0 is not None else caixa.x0
            rect_caixa = fitz.Rect(
                max(0.0, x0_red - 2.0),
                max(0.0, caixa.y0 - 2.0),
                min(largura_pagina, caixa.x1 + 2.0),
                min(altura_pagina, caixa.y1 + 2.0),
            )
            pagina_origem.add_redact_annot(rect_caixa, fill=False)
        for linha_div, _ in divisorias_a_mover.values():
            rect_linha = fitz.Rect(
                max(0.0, linha_div.x0 - 2.0),
                max(0.0, linha_div.y0 - 2.0),
                min(largura_pagina, linha_div.x1 + 2.0),
                min(altura_pagina, linha_div.y1 + 2.0),
            )
            pagina_origem.add_redact_annot(rect_linha, fill=False)

        for marc, _ in marcadores_a_mover.values():
            rect_marc = fitz.Rect(
                max(0.0, marc.x0 - 1.5),
                max(0.0, marc.y0 - 1.5),
                min(largura_pagina, marc.x1 + 1.5),
                min(altura_pagina, marc.y1 + 1.5),
            )
            pagina_origem.add_redact_annot(rect_marc, fill=False)

        pagina_origem.apply_redactions(
            images=fitz.PDF_REDACT_IMAGE_NONE,
            graphics=fitz.PDF_REDACT_LINE_ART_REMOVE_IF_TOUCHED,
            text=fitz.PDF_REDACT_TEXT_NONE,
        )

    # Passo 3 (Renderização): desenha blocos afetados, divisórias e marcadores vetoriais deslocados
    pagina_atual = pagina_origem
    indice_pagina_atual = indice_pagina
    na_pagina_origem = True
    cursor_y = 0.0

    def _criar_pagina_continuacao() -> tuple[fitz.Page, int, float, bool]:
        novo_indice = indice_pagina_atual + 1
        nova_pagina = doc.new_page(pno=novo_indice, width=largura_pagina, height=altura_pagina)
        return nova_pagina, novo_indice, margem_superior, False

    for ordem_idx, idx in enumerate(indices_afetados):
        bloco = blocos_pagina[idx]
        texto_bloco = conteudos_por_id[bloco.id].strip()
        if not texto_bloco:
            continue

        x0_seg, x1_seg = _largura_segura_bloco(bloco, largura_pagina, blocos_pagina)
        largura_bloco = x1_seg - x0_seg
        css_bloco = _montar_css_bloco(bloco)

        if na_pagina_origem:
            y0_planejado = posicoes_y_iniciais[idx]
            cursor_y = max(cursor_y, y0_planejado)
        else:
            if ordem_idx > 0 and cursor_y > margem_superior + 1.0:
                bloco_ant = blocos_pagina[indices_afetados[ordem_idx - 1]]
                gap_orig = float(bloco.bbox[1]) - float(bloco_ant.bbox[3])
                cursor_y += min(max(4.0, gap_orig), 22.0)

        # Se este bloco abre uma caixa sombreada movida/expandida, desenha o fundo e a borda
        # esquerda redimensionados ANTES de inserir o texto (overlay=True sobre o fundo da página).
        caixa_iniciada = caixas_a_mover.get(idx)
        if caixa_iniciada and caixa_iniciada.indices_blocos:
            altura_interna_est = 0.0
            for pos_c, idx_c in enumerate(caixa_iniciada.indices_blocos):
                bloco_c = blocos_pagina[idx_c]
                txt_c = conteudos_por_id[bloco_c.id].strip()
                if not txt_c:
                    continue
                x0_c, x1_c = _largura_segura_bloco(bloco_c, largura_pagina, blocos_pagina)
                alt_c = _medir_altura_html(
                    _renderizar_markdown_bloco(md_parser, txt_c),
                    _montar_css_bloco(bloco_c),
                    x1_c - x0_c,
                    bloco_c.font_size,
                )
                altura_interna_est += alt_c
                if pos_c + 1 < len(caixa_iniciada.indices_blocos):
                    altura_interna_est += GAP_MINIMO_COLISAO

            if altura_interna_est > 0.0:
                y_box_top = max(0.0, cursor_y - caixa_iniciada.pad_top)
                y_box_bottom = min(
                    limite_inferior,
                    cursor_y + altura_interna_est + caixa_iniciada.pad_bottom,
                )
                if y_box_bottom > y_box_top + 8.0:
                    pagina_atual.draw_rect(
                        fitz.Rect(caixa_iniciada.x0, y_box_top, caixa_iniciada.x1, y_box_bottom),
                        color=None,
                        fill=caixa_iniciada.cor_fundo,
                        radius=0.05,
                        overlay=True,
                    )
                    if (
                        caixa_iniciada.borda_esq_x0 is not None
                        and caixa_iniciada.borda_esq_x1 is not None
                        and caixa_iniciada.cor_borda_esq is not None
                    ):
                        pagina_atual.draw_rect(
                            fitz.Rect(
                                caixa_iniciada.borda_esq_x0,
                                y_box_top,
                                caixa_iniciada.borda_esq_x1,
                                y_box_bottom,
                            ),
                            color=None,
                            fill=caixa_iniciada.cor_borda_esq,
                            overlay=True,
                        )

        marcador_desenhado = False

        def _desenhar_marcador_bloco(pagina_alvo: fitz.Page, y_topo_bloco: float) -> None:
            nonlocal marcador_desenhado
            if marcador_desenhado or idx not in marcadores_a_mover:
                return
            marc, offset_y = marcadores_a_mover[idx]
            cx = (marc.x0 + marc.x1) / 2.0
            cy = min(limite_inferior - 2.0, y_topo_bloco + offset_y)
            raio = max(1.2, min(marc.x1 - marc.x0, marc.y1 - marc.y0) / 2.0)
            pagina_alvo.draw_circle(
                fitz.Point(cx, cy),
                raio,
                color=marc.cor,
                fill=marc.cor,
                width=0.3,
            )
            marcador_desenhado = True

        restante_md = texto_bloco
        while restante_md:
            html_restante = _renderizar_markdown_bloco(md_parser, restante_md)
            altura_necessaria = _medir_altura_html(
                html_restante, css_bloco, largura_bloco, bloco.font_size
            )
            altura_caixa = altura_necessaria + FOLGA_ALTURA_BLOCO

            if na_pagina_origem:
                cursor_y = _ajustar_y_evitando_imagens(
                    cursor_y, altura_caixa, faixas_imagens_origem
                )

            espaco_disponivel = limite_inferior - cursor_y

            # Caso 1: cabe integralmente no espaço restante da página atual
            if altura_caixa <= espaco_disponivel:
                _desenhar_marcador_bloco(pagina_atual, cursor_y)
                _inserir_html_seguro(
                    pagina_atual,
                    _retangulo_seguro(x0_seg, cursor_y, x1_seg, cursor_y + altura_caixa),
                    html_restante,
                    css_bloco,
                )
                cursor_y += altura_necessaria
                break

            # Caso 2: não cabe no restante da página atual, mas cabe inteiro em uma página limpa
            if altura_caixa <= altura_util_pagina and cursor_y > margem_superior + 1.0:
                (
                    pagina_atual,
                    indice_pagina_atual,
                    cursor_y,
                    na_pagina_origem,
                ) = _criar_pagina_continuacao()
                continue

            # Caso 3: bloco maior que o espaço disponível — divide sem truncar
            parte_md, proximo_restante = _dividir_markdown_para_caber(
                restante_md,
                css_bloco,
                largura_bloco,
                espaco_disponivel,
                md_parser,
                bloco.font_size,
            )

            if not parte_md:
                if cursor_y > margem_superior + 1.0:
                    (
                        pagina_atual,
                        indice_pagina_atual,
                        cursor_y,
                        na_pagina_origem,
                    ) = _criar_pagina_continuacao()
                    continue
                _desenhar_marcador_bloco(pagina_atual, cursor_y)
                pagina_atual.insert_htmlbox(
                    _retangulo_seguro(x0_seg, cursor_y, x1_seg, limite_inferior),
                    html_restante,
                    css=css_bloco,
                    scale_low=0.6,
                )
                cursor_y = limite_inferior
                break

            html_parte = _renderizar_markdown_bloco(md_parser, parte_md)
            altura_parte = _medir_altura_html(
                html_parte, css_bloco, largura_bloco, bloco.font_size
            )
            y1_parte = min(limite_inferior, cursor_y + altura_parte + FOLGA_ALTURA_BLOCO)
            _desenhar_marcador_bloco(pagina_atual, cursor_y)
            _inserir_html_seguro(
                pagina_atual,
                _retangulo_seguro(x0_seg, cursor_y, x1_seg, y1_parte),
                html_parte,
                css_bloco,
            )

            restante_md = proximo_restante
            if restante_md:
                (
                    pagina_atual,
                    indice_pagina_atual,
                    cursor_y,
                    na_pagina_origem,
                ) = _criar_pagina_continuacao()
            else:
                cursor_y += altura_parte

        # Redesenha a linha divisória horizontal associada logo abaixo da nova posição do bloco
        if idx in divisorias_a_mover:
            linha_div, gap_div = divisorias_a_mover[idx]
            y_linha_nova = min(limite_inferior - 2.0, cursor_y + gap_div)
            pagina_atual.draw_line(
                fitz.Point(linha_div.x0, y_linha_nova),
                fitz.Point(linha_div.x1, y_linha_nova),
                color=linha_div.cor,
                width=linha_div.espessura,
            )
            cursor_y = y_linha_nova + linha_div.espessura + 2.0

        caixa_bloco_atual = caixa_por_bloco.get(idx)
        if (
            caixa_bloco_atual
            and caixa_bloco_atual.indices_blocos
            and idx == caixa_bloco_atual.indices_blocos[-1]
            and caixa_bloco_atual.indices_blocos[0] in caixas_a_mover
        ):
            cursor_y += caixa_bloco_atual.pad_bottom

        cursor_y += GAP_MINIMO_COLISAO



def _aplicar_overlays_doc(doc: fitz.Document, overlays: list[OverlayItem]) -> None:
    """
    Insere imagens e assinaturas PNG/JPEG sobre as páginas do PDF usando coordenadas
    percentuais (`x_pct`, `y_pct`, `width_pct`, `height_pct`), independentes do zoom (RN-06.1).
    Valida limite de 2 MB por imagem e no máximo 10 overlays (RN-06.2).
    """
    if not overlays:
        return
    if len(overlays) > 10:
        raise ValueError("Máximo de 10 overlays permitidos por documento.")

    total_paginas = len(doc)
    for item in overlays:
        if item.page < 1 or item.page > total_paginas:
            continue
        dados_b64 = item.data_base64.split(",", 1)[-1]
        img_bytes = base64.b64decode(dados_b64)
        if len(img_bytes) > LIMITE_OVERLAY_BYTES:
            raise ValueError(f"Overlay '{item.id}' excede o limite de 2 MB.")

        pagina = doc[item.page - 1]
        largura = float(pagina.rect.width)
        altura = float(pagina.rect.height)

        x0 = (item.x_pct / 100.0) * largura
        y0 = (item.y_pct / 100.0) * altura
        x1 = min(largura, x0 + (item.width_pct / 100.0) * largura)
        y1 = min(altura, y0 + (item.height_pct / 100.0) * altura)

        rect = fitz.Rect(x0, y0, max(x0 + 8.0, x1), max(y0 + 8.0, y1))
        pagina.insert_image(rect, stream=img_bytes, keep_proportion=True, overlay=True)


def _serializar_doc_com_seguranca(
    doc: fitz.Document,
    preview: bool,
    security: SecurityOptions | None,
) -> bytes:
    """
    Serializa o documento PDF:
    - Em modo `preview=True`: sem compactação pesada e sem senha (RN-08.2).
    - Em modo `preview=False`: compactação otimizada e criptografia AES-256 opcional (RN-08.3).
    """
    if preview:
        return doc.tobytes(garbage=0, deflate=False)

    if security and security.user_password:
        permissoes = fitz.PDF_PERM_ACCESSIBILITY
        if security.allow_print:
            permissoes |= fitz.PDF_PERM_PRINT
        if security.allow_copy:
            permissoes |= fitz.PDF_PERM_COPY
        owner_pw = security.owner_password or security.user_password
        return doc.tobytes(
            garbage=3,
            deflate=True,
            encryption=fitz.PDF_ENCRYPT_AES_256,
            user_pw=security.user_password,
            owner_pw=owner_pw,
            permissions=permissoes,
        )

    return doc.tobytes(garbage=3, deflate=True)


def finalizar_pdf_com_overlays_e_seguranca(
    pdf_bytes: bytes,
    overlays: list[OverlayItem] | None = None,
    security: SecurityOptions | None = None,
    preview: bool = False,
) -> bytes:
    """
    Aplica overlays de imagem/assinatura e/ou criptografia AES-256 sobre um PDF já gerado
    (ex.: saída do WeasyPrint em RF-02 ou fallback sem PDF base).
    """
    if not overlays and (preview or not security):
        return pdf_bytes

    doc = fitz.open(stream=pdf_bytes, filetype="pdf")
    try:
        if overlays:
            _aplicar_overlays_doc(doc, overlays)
        return _serializar_doc_com_seguranca(doc, preview=preview, security=security)
    finally:
        doc.close()


def aplicar_patch_pdf_original(
    payload: ExportPdfRequest,
    pdf_bytes_override: bytes | None = None,
) -> bytes:
    """
    Aplica Patching In-Place com Reflow Cirúrgico e Paginação Automática no PDF original:
    - Páginas e seções sem edição nem colisão permanecem 100% intocadas.
    - Blocos que crescem deslocam apenas os blocos imediatamente abaixo, suas linhas
      divisórias horizontais e seus marcadores vetoriais de lista, absorvendo a diferença
      no espaço em branco e desviando de imagens sem partir parágrafos.
    - Quando o limite inferior da página é ultrapassado, cria páginas de continuação.
    - Em modo `preview=True`, serializa sem garbage collection/recompactação pesada.
    """
    if pdf_bytes_override is not None:
        pdf_bytes = pdf_bytes_override
    else:
        assert payload.original_pdf_base64 is not None
        pdf_bytes = base64.b64decode(payload.original_pdf_base64)

    doc = fitz.open(stream=pdf_bytes, filetype="pdf")
    total_paginas_original = len(doc)

    blocos_editados = _extrair_blocos_editados(payload.markdown)
    md_parser = MarkdownIt("commonmark", {"breaks": True, "html": False}).enable("table")

    blocos_por_pagina: dict[int, list[BlocoLayout]] = {}
    for bloco in payload.blocks:
        if len(bloco.bbox) < 4:
            continue
        blocos_por_pagina.setdefault(bloco.page, []).append(bloco)

    for lista in blocos_por_pagina.values():
        lista.sort(key=lambda b: (b.bbox[1], b.bbox[0]))

    for numero_pagina in sorted(blocos_por_pagina.keys(), reverse=True):
        if numero_pagina < 1 or numero_pagina > total_paginas_original:
            continue

        blocos_pagina = blocos_por_pagina[numero_pagina]
        conteudos_por_id: dict[str, str] = {}
        modificados_ids: set[str] = set()

        for bloco in blocos_pagina:
            if bloco.read_only:
                conteudos_por_id[bloco.id] = bloco.original_markdown
                continue
            novo_md = blocos_editados.get(bloco.id, bloco.original_markdown)
            conteudos_por_id[bloco.id] = novo_md
            if (
                _normalizar_comparacao(novo_md) != _normalizar_comparacao(bloco.original_markdown)
                or _possui_tarja_lgpd(novo_md)
            ):
                modificados_ids.add(bloco.id)

        if not modificados_ids:
            continue

        _processar_pagina_com_reflow_cirurgico(
            doc=doc,
            indice_pagina=numero_pagina - 1,
            blocos_pagina=blocos_pagina,
            conteudos_por_id=conteudos_por_id,
            modificados_ids=modificados_ids,
            total_paginas_original=total_paginas_original,
            md_parser=md_parser,
        )

    if payload.overlays:
        _aplicar_overlays_doc(doc, payload.overlays)

    saida = _serializar_doc_com_seguranca(
        doc,
        preview=payload.preview,
        security=None if payload.preview else payload.security,
    )
    doc.close()
    return saida


def gerar_pdf_de_markdown(
    payload: ExportPdfRequest,
    pdf_bytes_override: bytes | None = None,
) -> bytes:
    """
    Ponto de entrada da exportação:
    - Usa Patching In-Place com Reflow Cirúrgico sempre que o PDF original (via Base64 ou
      cache de sessão) e os blocos mapeados forem enviados.
    - Caso contrário, gera um PDF limpo via WeasyPrint.
    """
    if (pdf_bytes_override is not None or payload.original_pdf_base64) and payload.blocks:
        return aplicar_patch_pdf_original(payload, pdf_bytes_override=pdf_bytes_override)

    md_parser = MarkdownIt("commonmark", {"breaks": True, "html": False}).enable("table")
    markdown_limpo = REGEX_MARCADOR_BLOCO.sub("", payload.markdown)
    markdown_tarjado = _aplicar_tarjas_lgpd_em_markdown(markdown_limpo)
    html_corpo = _substituir_placeholders_tarja_html(md_parser.render(markdown_tarjado))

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

    pdf_bytes = HTML(string=html_completo).write_pdf()
    return finalizar_pdf_com_overlays_e_seguranca(
        pdf_bytes=pdf_bytes,
        overlays=payload.overlays,
        security=None if payload.preview else payload.security,
        preview=payload.preview,
    )
