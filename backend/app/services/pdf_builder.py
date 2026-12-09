import base64
import re
import fitz  # PyMuPDF
from markdown_it import MarkdownIt
from weasyprint import HTML
from app.schemas.pdf_schemas import BlocoLayout, ExportPdfRequest

REGEX_MARCADOR_BLOCO = re.compile(r"<!--\s*block:([a-zA-Z0-9_-]+)\s*-->")
REGEX_IMAGEM_ASSET = re.compile(r"!\[[^\]]*\]\(asset://[^)]+\)")

# Folgas e limites padrão usados no motor de reflow dinâmico e paginação automática
FOLGA_ALTURA_BLOCO = 6.0
GAP_MINIMO_ENTRE_BLOCOS = 6.0
MARGEM_LATERAL_MINIMA = 20.0
MARGEM_SUPERIOR_CONTINUACAO = 48.0
MARGEM_INFERIOR_PAGINA_UNICA = 36.0
PROPORCAO_LIMITE_INFERIOR_MULTIPAGINA = 0.92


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


def _montar_css_bloco(bloco: BlocoLayout) -> str:
    """Gera o CSS tipográfico fiel ao bloco original (sem ligaduras problemáticas)."""
    return f"""
    * {{
        font-family: {bloco.font_family};
        font-size: {bloco.font_size}pt;
        color: {bloco.color};
        line-height: 1.32;
        font-variant-ligatures: none;
        margin: 0;
        padding: 0;
    }}
    p {{ text-align: {bloco.align}; margin-bottom: 3pt; }}
    h1, h2, h3 {{ font-size: {bloco.font_size}pt; font-weight: bold; color: {bloco.color}; }}
    ul, ol {{ padding-left: 14pt; }}
    li {{ margin-bottom: 2pt; }}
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
        # Fallback defensivo caso o Story encontre marcação inesperada
        texto_plano = re.sub(r"<[^>]+>", " ", html).strip()
        chars_por_linha = max(12.0, largura_segura / max(4.5, font_size * 0.55))
        linhas_estimadas = max(1, int(len(texto_plano) / chars_por_linha) + 1)
        return float(linhas_estimadas * font_size * 1.4)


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

    # Verifica se existe coluna vizinha à direita na mesma faixa vertical do bloco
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
        # Expande até a margem direita simétrica da página (ou maior x1 já usado na página)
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

    # 1. Tenta dividir respeitando parágrafos/linhas inteiras
    linhas = texto.splitlines()
    if len(linhas) > 1:
        melhor_idx = 0
        for idx in range(1, len(linhas) + 1):
            candidato = "\n".join(linhas[:idx]).strip()
            altura = _medir_altura_html(
                md_parser.render(candidato), css_bloco, largura, font_size
            )
            if altura + FOLGA_ALTURA_BLOCO <= altura_disponivel:
                melhor_idx = idx
            else:
                break

        if melhor_idx > 0:
            parte = "\n".join(linhas[:melhor_idx]).strip()
            restante = "\n".join(linhas[melhor_idx:]).strip()
            return parte, restante

    # 2. Fallback: busca binária por palavras para um único parágrafo gigante
    palavras = texto.split()
    if len(palavras) <= 1:
        return texto, ""

    esquerda, direita = 1, len(palavras)
    melhor = 0
    while esquerda <= direita:
        meio = (esquerda + direita) // 2
        candidato = " ".join(palavras[:meio])
        altura = _medir_altura_html(
            md_parser.render(candidato), css_bloco, largura, font_size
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


def _aplicar_patch_simples_pagina(
    pagina: fitz.Page,
    alteracoes: list[tuple[BlocoLayout, str, float]],
    blocos_pagina: list[BlocoLayout],
    md_parser: MarkdownIt,
) -> None:
    """
    Caminho rápido (sem estouro de altura): aplica redaction apenas nos blocos
    modificados e mantém todos os demais blocos da página 100% intocados.
    """
    retangulos: list[tuple[BlocoLayout, str, fitz.Rect, float]] = []
    for bloco, novo_md, altura_real in alteracoes:
        x0, y0, x1, y1 = bloco.bbox[:4]
        rect_redact = _retangulo_seguro(max(0.0, x0 - 1.0), max(0.0, y0 - 1.0), x1 + 2.0, y1 + 1.5)
        pagina.add_redact_annot(rect_redact, fill=(1, 1, 1))
        retangulos.append((bloco, novo_md, rect_redact, altura_real))

    pagina.apply_redactions(images=fitz.PDF_REDACT_IMAGE_NONE)

    largura_pagina = float(pagina.rect.width)
    altura_pagina = float(pagina.rect.height)
    for bloco, novo_md, rect_base, altura_real in retangulos:
        if not novo_md.strip():
            continue

        html_bloco = md_parser.render(novo_md)
        css_bloco = _montar_css_bloco(bloco)
        x0_seg, x1_seg = _largura_segura_bloco(bloco, largura_pagina, blocos_pagina)
        altura_caixa = max(rect_base.height + 4.0, altura_real + FOLGA_ALTURA_BLOCO)
        y1_seg = min(altura_pagina - 8.0, rect_base.y0 + altura_caixa)

        _inserir_html_seguro(
            pagina,
            _retangulo_seguro(x0_seg, rect_base.y0, x1_seg, y1_seg),
            html_bloco,
            css_bloco,
        )


def _aplicar_reflow_e_paginacao_pagina(
    doc: fitz.Document,
    indice_pagina: int,
    blocos_pagina: list[BlocoLayout],
    conteudos_por_id: dict[str, str],
    primeiro_indice_reflow: int,
    total_paginas_original: int,
    md_parser: MarkdownIt,
) -> None:
    """
    Executa redimensionamento dinâmico de blocos e redistribuição vertical do conteúdo
    subsequente a partir do primeiro bloco que estourou a altura original.
    Quando o conteúdo ultrapassa o limite inferior da página, cria automaticamente
    páginas de continuação preservando margens e estilo tipográfico.
    """
    pagina_origem = doc[indice_pagina]
    largura_pagina = float(pagina_origem.rect.width)
    altura_pagina = float(pagina_origem.rect.height)
    margem_superior, limite_inferior = _calcular_limites_pagina(
        pagina_origem, blocos_pagina, total_paginas_original
    )
    altura_util_pagina = max(100.0, limite_inferior - margem_superior)

    # 1. Blocos antes do ponto de reflow que foram editados (sem estourar) usam patch local;
    #    todos os blocos a partir de `primeiro_indice_reflow` entram na fila de redistribuição.
    blocos_antes_editados: list[tuple[BlocoLayout, str, float]] = []
    for bloco in blocos_pagina[:primeiro_indice_reflow]:
        novo_md = conteudos_por_id[bloco.id]
        if _normalizar_comparacao(novo_md) != _normalizar_comparacao(bloco.original_markdown):
            x0_seg, x1_seg = _largura_segura_bloco(bloco, largura_pagina, blocos_pagina)
            altura_real = _medir_altura_html(
                md_parser.render(novo_md),
                _montar_css_bloco(bloco),
                x1_seg - x0_seg,
                bloco.font_size,
            )
            blocos_antes_editados.append((bloco, novo_md, altura_real))

    blocos_em_reflow = blocos_pagina[primeiro_indice_reflow:]

    # 2. Aplica redaction limpa na página original apenas nos blocos afetados (preserva imagens)
    for bloco, _, _ in blocos_antes_editados:
        x0, y0, x1, y1 = bloco.bbox[:4]
        pagina_origem.add_redact_annot(
            _retangulo_seguro(max(0.0, x0 - 1.0), max(0.0, y0 - 1.0), x1 + 2.0, y1 + 1.5),
            fill=(1, 1, 1),
        )

    for bloco in blocos_em_reflow:
        x0, y0, x1, y1 = bloco.bbox[:4]
        pagina_origem.add_redact_annot(
            _retangulo_seguro(max(0.0, x0 - 1.0), max(0.0, y0 - 1.0), x1 + 2.0, y1 + 1.5),
            fill=(1, 1, 1),
        )

    pagina_origem.apply_redactions(images=fitz.PDF_REDACT_IMAGE_NONE)

    # 3. Reinsere blocos editados anteriores ao reflow em suas posições originais
    for bloco, novo_md, altura_real in blocos_antes_editados:
        if not novo_md.strip():
            continue
        x0_seg, x1_seg = _largura_segura_bloco(bloco, largura_pagina, blocos_pagina)
        y0_orig = max(0.0, float(bloco.bbox[1]) - 1.0)
        altura_caixa = max(
            float(bloco.bbox[3] - bloco.bbox[1]) + 4.0,
            altura_real + FOLGA_ALTURA_BLOCO,
        )
        _inserir_html_seguro(
            pagina_origem,
            _retangulo_seguro(x0_seg, y0_orig, x1_seg, min(limite_inferior, y0_orig + altura_caixa)),
            md_parser.render(novo_md),
            _montar_css_bloco(bloco),
        )

    # 4. Redistribui sequencialmente os blocos em reflow, criando novas páginas quando necessário
    pagina_atual = pagina_origem
    indice_pagina_atual = indice_pagina
    cursor_y = max(margem_superior, float(blocos_em_reflow[0].bbox[1]) - 1.0)

    def _criar_pagina_continuacao() -> tuple[fitz.Page, int, float]:
        novo_indice = indice_pagina_atual + 1
        nova_pagina = doc.new_page(pno=novo_indice, width=largura_pagina, height=altura_pagina)
        return nova_pagina, novo_indice, margem_superior

    for idx_fluxo, bloco in enumerate(blocos_em_reflow):
        texto_bloco = conteudos_por_id[bloco.id].strip()
        if not texto_bloco:
            continue

        # Preserva o espaçamento vertical original entre blocos consecutivos
        if idx_fluxo > 0:
            bloco_anterior = blocos_em_reflow[idx_fluxo - 1]
            gap_original = float(bloco.bbox[1]) - float(bloco_anterior.bbox[3])
            gap_efetivo = min(max(GAP_MINIMO_ENTRE_BLOCOS, gap_original), 28.0)
            # Evita aplicar gap no topo recém-iniciado de uma página de continuação
            if cursor_y > margem_superior + 1.0:
                cursor_y += gap_efetivo

        x0_seg, x1_seg = _largura_segura_bloco(bloco, largura_pagina, blocos_pagina)
        largura_bloco = x1_seg - x0_seg
        css_bloco = _montar_css_bloco(bloco)

        restante_md = texto_bloco
        while restante_md:
            html_restante = md_parser.render(restante_md)
            altura_necessaria = _medir_altura_html(
                html_restante, css_bloco, largura_bloco, bloco.font_size
            )
            altura_caixa = altura_necessaria + FOLGA_ALTURA_BLOCO
            espaco_disponivel = limite_inferior - cursor_y

            # Caso 1: cabe integralmente no espaço restante da página atual
            if altura_caixa <= espaco_disponivel:
                _inserir_html_seguro(
                    pagina_atual,
                    _retangulo_seguro(x0_seg, cursor_y, x1_seg, cursor_y + altura_caixa),
                    html_restante,
                    css_bloco,
                )
                cursor_y += altura_necessaria + 2.0
                break

            # Caso 2: não cabe no restante da página atual, mas cabe inteiro em uma página limpa
            if altura_caixa <= altura_util_pagina and cursor_y > margem_superior + 1.0:
                pagina_atual, indice_pagina_atual, cursor_y = _criar_pagina_continuacao()
                continue

            # Caso 3: bloco maior que o espaço disponível (ou maior que 1 página inteira) — divide sem truncar
            parte_md, proximo_restante = _dividir_markdown_para_caber(
                restante_md,
                css_bloco,
                largura_bloco,
                espaco_disponivel,
                md_parser,
                bloco.font_size,
            )

            if not parte_md:
                # Sem espaço útil restante na página atual: avança para nova página
                if cursor_y > margem_superior + 1.0:
                    pagina_atual, indice_pagina_atual, cursor_y = _criar_pagina_continuacao()
                    continue
                # Fallback extremo de segurança (evita loop infinito caso uma única palavra exceda a altura)
                pagina_atual.insert_htmlbox(
                    _retangulo_seguro(x0_seg, cursor_y, x1_seg, limite_inferior),
                    html_restante,
                    css=css_bloco,
                    scale_low=0.6,
                )
                cursor_y = limite_inferior
                break

            html_parte = md_parser.render(parte_md)
            altura_parte = _medir_altura_html(
                html_parte, css_bloco, largura_bloco, bloco.font_size
            )
            y1_parte = min(limite_inferior, cursor_y + altura_parte + FOLGA_ALTURA_BLOCO)
            _inserir_html_seguro(
                pagina_atual,
                _retangulo_seguro(x0_seg, cursor_y, x1_seg, y1_parte),
                html_parte,
                css_bloco,
            )

            restante_md = proximo_restante
            if restante_md:
                pagina_atual, indice_pagina_atual, cursor_y = _criar_pagina_continuacao()
            else:
                cursor_y += altura_parte + 2.0


def aplicar_patch_pdf_original(
    payload: ExportPdfRequest,
    pdf_bytes_override: bytes | None = None,
) -> bytes:
    """
    Aplica Patching In-Place com Reflow Dinâmico e Paginação Automática no PDF original:
    - Páginas sem edição permanecem 100% intocadas.
    - Blocos editados que cabem no espaço original usam Patching In-Place cirúrgico.
    - Blocos que crescem além da caixa original expandem dinamicamente, empurrando os
      blocos subsequentes para baixo e criando páginas de continuação quando necessário.
    - Em modo `preview=True`, serializa sem garbage collection/recompactação pesada para
      reduzir latência na atualização em tempo real.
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

    # Agrupa todos os blocos válidos por página na ordem vertical de leitura
    blocos_por_pagina: dict[int, list[BlocoLayout]] = {}
    for bloco in payload.blocks:
        if len(bloco.bbox) < 4:
            continue
        blocos_por_pagina.setdefault(bloco.page, []).append(bloco)

    for lista in blocos_por_pagina.values():
        lista.sort(key=lambda b: (b.bbox[1], b.bbox[0]))

    # Percorre páginas em ordem decrescente para que inserções de páginas de continuação
    # nunca desloquem o índice das páginas anteriores que ainda serão processadas.
    for numero_pagina in sorted(blocos_por_pagina.keys(), reverse=True):
        if numero_pagina < 1 or numero_pagina > total_paginas_original:
            continue

        blocos_pagina = blocos_por_pagina[numero_pagina]
        pagina = doc[numero_pagina - 1]
        largura_pagina = float(pagina.rect.width)
        _, limite_inferior = _calcular_limites_pagina(
            pagina, blocos_pagina, total_paginas_original
        )

        conteudos_por_id: dict[str, str] = {}
        alteracoes_simples: list[tuple[BlocoLayout, str, float]] = []
        primeiro_indice_reflow: int | None = None

        for idx, bloco in enumerate(blocos_pagina):
            novo_md = blocos_editados.get(bloco.id, bloco.original_markdown)
            conteudos_por_id[bloco.id] = novo_md

            if _normalizar_comparacao(novo_md) == _normalizar_comparacao(bloco.original_markdown):
                continue

            x0_seg, x1_seg = _largura_segura_bloco(bloco, largura_pagina, blocos_pagina)
            altura_real = _medir_altura_html(
                md_parser.render(novo_md),
                _montar_css_bloco(bloco),
                x1_seg - x0_seg,
                bloco.font_size,
            )
            alteracoes_simples.append((bloco, novo_md, altura_real))

            # Verifica se o bloco editado ultrapassa o próximo bloco ou o limite inferior da página
            y0_bloco = float(bloco.bbox[1])
            y1_novo = y0_bloco + altura_real + FOLGA_ALTURA_BLOCO
            limite_proximo = (
                float(blocos_pagina[idx + 1].bbox[1]) - GAP_MINIMO_ENTRE_BLOCOS
                if idx + 1 < len(blocos_pagina)
                else limite_inferior
            )
            estourou_espaco = y1_novo > min(limite_proximo, limite_inferior)

            if estourou_espaco and primeiro_indice_reflow is None:
                primeiro_indice_reflow = idx

        if not alteracoes_simples:
            continue

        if primeiro_indice_reflow is None:
            _aplicar_patch_simples_pagina(pagina, alteracoes_simples, blocos_pagina, md_parser)
        else:
            _aplicar_reflow_e_paginacao_pagina(
                doc=doc,
                indice_pagina=numero_pagina - 1,
                blocos_pagina=blocos_pagina,
                conteudos_por_id=conteudos_por_id,
                primeiro_indice_reflow=primeiro_indice_reflow,
                total_paginas_original=total_paginas_original,
                md_parser=md_parser,
            )

    # Modo preview evita garbage collection e recompactação pesada (muito mais rápido no Render)
    if payload.preview:
        saida = doc.tobytes(garbage=0, deflate=False)
    else:
        saida = doc.tobytes(garbage=3, deflate=True)

    doc.close()
    return saida


def gerar_pdf_de_markdown(
    payload: ExportPdfRequest,
    pdf_bytes_override: bytes | None = None,
) -> bytes:
    """
    Ponto de entrada da exportação:
    - Usa Patching In-Place com Reflow Dinâmico sempre que o PDF original (via Base64 ou
      cache de sessão) e os blocos mapeados forem enviados.
    - Caso contrário, gera um PDF limpo via WeasyPrint.
    """
    if (pdf_bytes_override is not None or payload.original_pdf_base64) and payload.blocks:
        return aplicar_patch_pdf_original(payload, pdf_bytes_override=pdf_bytes_override)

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
