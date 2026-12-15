import base64
from collections import Counter
import hashlib
import re
import unicodedata
import fitz  # PyMuPDF
from app.schemas.pdf_schemas import (
    AssetImagem,
    BlocoLayout,
    ParsePdfResponse,
    SecaoDocumento,
)
from app.services.ocr_service import executar_ocr_pagina

# Limiar mínimo de caracteres para considerar que a página possui texto nativo
LIMIAR_TEXTO_NATIVO = 20

# Padrões de listas (bullets, letras e numeradas 1., 2., 3.)
REGEX_BULLET = re.compile(r"^(?:[•◦▪▫]\s*|[–—\-]\s+)(.+)$")
REGEX_LISTA_NUMERADA = re.compile(r"^\d+\.\s+.+$")
REGEX_LISTA_LETRADA = re.compile(r"^[a-z]\)\s+.+$")
REGEX_SUBSECAO_NUMERADA = re.compile(r"^\d+\.\d+\.?\s+.+$")
REGEX_SECAO_NUMERADA = re.compile(r"^\d+\.\s+[A-ZÁÉÍÓÚÂÊÔÃÕÇ].+$")

# Caracteres típicos de ToUnicode CMap corrompido em fontes customizadas:
# - U+FFFD (replacement char)
# - Área de Uso Privado (U+E000–U+F8FF)
# - Extensões fonéticas IPA (U+0250–U+02AF, ex.: 'ɨ' em "tela_0ɨ" no lugar de "tela_01")
REGEX_CMAP_CORROMPIDO = re.compile(r"[\uFFFD\uE000-\uF8FF\u0250-\u02AF]")
REGEX_CONTROLE_INVALIDO = re.compile(r"[\x00-\x08\x0B\x0C\x0E-\x1F\x7F]")


def _sanitizar_texto_extraido(texto: str) -> str:
    """
    Normaliza ligaduras tipográficas (ﬁ → fi, ﬂ → fl, ﬀ → ff, etc.) via NFKC e remove
    caracteres de controle invisíveis sem afetar acentuação ou símbolos Unicode válidos
    (R$, €, §, º, ª, ±, °C, —).
    """
    normalizado = unicodedata.normalize("NFKC", texto)
    return REGEX_CONTROLE_INVALIDO.sub("", normalizado)


def _detectar_encoding_corrompido(texto: str) -> bool:
    """
    Identifica se o texto extraído nativamente contém glifos característicos de tabela
    ToUnicode CMap corrompida (como `tela_0ɨ`, U+FFFD ou caracteres da Private Use Area).
    """
    if not texto.strip():
        return False
    return bool(REGEX_CMAP_CORROMPIDO.search(texto))


def calcular_hash_secao(trecho_markdown: str) -> str:
    """Calcula um hash SHA-256 curto (12 hex chars) do conteúdo de uma seção (RN-03.2)."""
    normalizado = "\n".join(linha.rstrip() for linha in trecho_markdown.strip().splitlines())
    return hashlib.sha256(normalizado.encode("utf-8")).hexdigest()[:12]


def extrair_secoes_markdown(markdown: str) -> list[SecaoDocumento]:
    """
    Mapeia todos os cabeçalhos (#, ##, ###) do Markdown com seus intervalos de linha,
    prévia econômica (<= 120 caracteres, RN-03.1), contagem de caracteres, hash SHA-256
    curto para controle de concorrência (RN-03.2) e página inferida.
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
        fim_efetivo = max(linha_inicio, linha_fim)
        trecho_linhas = linhas[linha_inicio - 1 : fim_efetivo]
        trecho_texto = "\n".join(trecho_linhas)

        # Extrai prévia limpa sem marcadores internos limitada a 120 caracteres (RN-03.1)
        linhas_corpo = [
            re.sub(r"<!--\s*block:[a-zA-Z0-9_-]+\s*-->", "", l).strip()
            for l in trecho_linhas[1:]
        ]
        texto_corpo_limpo = " ".join(l for l in linhas_corpo if l)
        previa = texto_corpo_limpo[:120]

        # Infere número da página se houver marcador <!-- block:pX-bY --> próximo
        pagina_inferida: int | None = None
        janela_busca = linhas[max(0, linha_inicio - 3) : fim_efetivo]
        for l_busca in janela_busca:
            m_pag = re.search(r"<!--\s*block:p(\d+)-", l_busca)
            if m_pag:
                pagina_inferida = int(m_pag.group(1))
                break

        secoes.append(
            SecaoDocumento(
                id=f"sec-{idx + 1}",
                title=titulo,
                level=nivel,
                startLine=linha_inicio,
                endLine=fim_efetivo,
                preview=previa,
                char_count=len(trecho_texto),
                content_hash=calcular_hash_secao(trecho_texto),
                page=pagina_inferida,
            )
        )
    return secoes


def _calcular_tamanho_fonte_corpo(doc: fitz.Document) -> float:
    """Calcula o tamanho predominante da fonte de parágrafo no documento."""
    contagem: Counter[float] = Counter()
    for pagina in doc:
        dados = pagina.get_text("dict")
        for bloco in dados.get("blocks", []):
            if bloco.get("type") != 0:
                continue
            for linha in bloco.get("lines", []):
                for span in linha.get("spans", []):
                    texto = _sanitizar_texto_extraido(span.get("text", "")).strip()
                    if texto:
                        tamanho = round(float(span.get("size", 11.0)), 1)
                        contagem[tamanho] += len(texto)

    return contagem.most_common(1)[0][0] if contagem else 11.0


def _detectar_familia_fonte(nome_fonte: str) -> str:
    """Classifica a fonte original do PDF em serif, monospace ou sans-serif."""
    f = nome_fonte.lower()
    if any(k in f for k in ("mono", "courier", "consolas", "code", "menlo")):
        return "monospace"
    if any(k in f for k in ("times", "serif", "georgia", "garamond", "cambria", "palatino", "minion", "cmr")):
        return "serif"
    return "sans-serif"


def _int_para_hex(cor_int: int) -> str:
    """Converte inteiro RGB do PyMuPDF para string hexadecimal #rrggbb."""
    return f"#{cor_int & 0xFFFFFF:06x}"


def _span_eh_negrito(span: dict) -> bool:
    flags = int(span.get("flags", 0))
    fonte = str(span.get("font", "")).lower()
    return bool(flags & 16) or "bold" in fonte or "black" in fonte or "semibold" in fonte


def _span_eh_italico(span: dict) -> bool:
    flags = int(span.get("flags", 0))
    fonte = str(span.get("font", "")).lower()
    return bool(flags & 2) or "italic" in fonte or "oblique" in fonte


def _estimar_alinhamento(bbox: list[float], largura_pagina: float) -> str:
    """
    Estima o alinhamento horizontal do bloco (`left`, `center` ou `right`) com base
    nas margens esquerda e direita em relação à largura da página.
    """
    x0, _, x1, _ = bbox[:4]
    largura_bloco = max(0.0, x1 - x0)
    margem_esq = max(0.0, x0)
    margem_dir = max(0.0, largura_pagina - x1)

    if largura_bloco < largura_pagina * 0.72:
        if abs(margem_esq - margem_dir) < 18.0 and margem_esq > 36.0:
            return "center"
        if margem_esq > margem_dir + 36.0 and margem_dir <= 90.0:
            return "right"
    return "left"


def _formatar_linha_com_estilos(linha_dict: dict) -> tuple[str, float, bool, int, str]:
    """
    Reconstrói uma linha preservando negrito (**texto**) e itálico (*texto*) e
    normalizando ligaduras via NFKC.
    Retorna: (texto_md, tamanho_max, toda_negrito, cor_int, nome_fonte_dominante).
    """
    segmentos: list[tuple[str, bool, bool]] = []
    tamanhos: list[float] = []
    cores: list[int] = []
    fontes: Counter[str] = Counter()
    negritos = 0
    total_chars = 0

    for span in linha_dict.get("spans", []):
        texto = _sanitizar_texto_extraido(span.get("text", ""))
        if not texto:
            continue

        eh_bold = _span_eh_negrito(span)
        eh_italic = _span_eh_italico(span)
        chars_uteis = len(texto.strip())

        if chars_uteis > 0:
            tamanhos.append(round(float(span.get("size", 11.0)), 1))
            cores.append(int(span.get("color", 0)))
            fontes[str(span.get("font", ""))] += chars_uteis
            total_chars += chars_uteis
            if eh_bold:
                negritos += chars_uteis

        if segmentos and segmentos[-1][1] == eh_bold and segmentos[-1][2] == eh_italic:
            texto_ant, b, i = segmentos[-1]
            segmentos[-1] = (texto_ant + texto, b, i)
        else:
            segmentos.append((texto, eh_bold, eh_italic))

    partes: list[str] = []
    for texto, eh_bold, eh_italic in segmentos:
        if not texto.strip():
            partes.append(texto)
            continue
        espaco_esq = " " if texto.startswith(" ") else ""
        espaco_dir = " " if texto.endswith(" ") else ""
        miolo = texto.strip()
        if eh_bold and eh_italic:
            miolo = f"***{miolo}***"
        elif eh_bold:
            miolo = f"**{miolo}**"
        elif eh_italic:
            miolo = f"*{miolo}*"
        partes.append(f"{espaco_esq}{miolo}{espaco_dir}")

    texto_final = re.sub(r"\s{2,}", " ", "".join(partes)).strip()
    tamanho_max = max(tamanhos) if tamanhos else 11.0
    toda_negrito = total_chars > 0 and (negritos / total_chars) >= 0.85
    cor_principal = cores[0] if cores else 0
    fonte_dom = fontes.most_common(1)[0][0] if fontes else ""
    return texto_final, tamanho_max, toda_negrito, cor_principal, fonte_dom


def _limpar_marcadores_md(texto: str) -> str:
    return texto.replace("***", "").replace("**", "").replace("*", "").strip()


def _linha_inicia_item_lista(texto_limpo: str) -> bool:
    """Verifica se a linha inicia um item de lista (bullet, numerado ou alfabético)."""
    return bool(
        REGEX_BULLET.match(texto_limpo)
        or REGEX_LISTA_NUMERADA.match(texto_limpo)
        or REGEX_LISTA_LETRADA.match(texto_limpo)
    )


def _unir_bboxes(bboxes: list[list[float]]) -> list[float]:
    """Combina uma lista de bboxes `[x0, y0, x1, y1]` em um único retângulo envolvente."""
    return [
        round(min(b[0] for b in bboxes), 2),
        round(min(b[1] for b in bboxes), 2),
        round(max(b[2] for b in bboxes), 2),
        round(max(b[3] for b in bboxes), 2),
    ]



def _separar_bloco_por_colunas(bloco: dict) -> list[dict]:
    """
    Evita que o PyMuPDF funda duas colunas lado a lado na mesma faixa vertical em um
    único bloco largo. Divide linhas com vão horizontal largo (>= max(40pt, 3.5 * fonte))
    e agrupa as sublinhas por faixa horizontal contínua, retornando um bloco por coluna.
    """
    linhas_raw = bloco.get("lines", [])
    if not linhas_raw:
        return []

    sublinhas: list[dict] = []
    for linha_dict in linhas_raw:
        spans_validos = [
            s for s in linha_dict.get("spans", [])
            if s.get("text", "").strip() and len(s.get("bbox", [])) >= 4
        ]
        if not spans_validos:
            continue

        spans_ordenados = sorted(spans_validos, key=lambda s: float(s["bbox"][0]))
        grupos_spans: list[list[dict]] = [[spans_ordenados[0]]]

        for span in spans_ordenados[1:]:
            ant = grupos_spans[-1][-1]
            tam_ref = max(float(ant.get("size", 11.0)), float(span.get("size", 11.0)))
            gap_x = float(span["bbox"][0]) - float(ant["bbox"][2])
            if gap_x >= max(40.0, tam_ref * 3.5):
                grupos_spans.append([span])
            else:
                grupos_spans[-1].append(span)

        for grupo in grupos_spans:
            bbox_grupo = _unir_bboxes([list(map(float, s["bbox"][:4])) for s in grupo])
            sublinhas.append({"bbox": bbox_grupo, "spans": grupo})

    if not sublinhas:
        return []

    # Agrupa sublinhas em colunas horizontais disjuntas (tolerância de 24pt)
    colunas: list[dict] = []
    for sub in sorted(sublinhas, key=lambda item: (item["bbox"][0], item["bbox"][1])):
        x0_s, _, x1_s, _ = sub["bbox"]
        encaixou = False
        for col in colunas:
            if x0_s <= col["x1"] + 24.0 and x1_s >= col["x0"] - 24.0:
                col["lines"].append(sub)
                col["x0"] = min(col["x0"], x0_s)
                col["x1"] = max(col["x1"], x1_s)
                encaixou = True
                break
        if not encaixou:
            colunas.append({"x0": x0_s, "x1": x1_s, "lines": [sub]})

    if len(colunas) <= 1:
        return [bloco]

    blocos_separados: list[dict] = []
    for col in sorted(colunas, key=lambda c: c["x0"]):
        linhas_col = sorted(col["lines"], key=lambda item: (item["bbox"][1], item["bbox"][0]))
        bbox_col = _unir_bboxes([item["bbox"] for item in linhas_col])
        blocos_separados.append({"type": 0, "bbox": bbox_col, "lines": linhas_col})
    return blocos_separados


def _converter_bloco_texto(
    bloco: dict,
    tamanho_corpo: float,
    largura_pagina: float,
) -> list[tuple[str, float, str, str, str, list[float]]]:
    """
    Converte um bloco de texto do PyMuPDF em um ou mais itens estruturados
    `(markdown, font_size, font_family, color_hex, align, bbox)`.
    Quando um mesmo bloco do PyMuPDF agrupa múltiplos itens de lista (numerados,
    marcadores ou alfabéticos), quebra cada item em seu próprio bloco com bbox individual.
    """
    linhas_raw = bloco.get("lines", [])
    if not linhas_raw:
        return []

    bbox_bloco = [round(float(v), 2) for v in bloco.get("bbox", [0, 0, largura_pagina, 0])]
    linhas_proc: list[tuple[str, float, bool, int, str, list[float]]] = []
    fontes_bloco: Counter[str] = Counter()

    for linha_dict in linhas_raw:
        texto_md, tam, bold, cor, fonte_dom = _formatar_linha_com_estilos(linha_dict)
        if texto_md:
            bbox_linha = [
                round(float(v), 2) for v in linha_dict.get("bbox", bbox_bloco)
            ]
            linhas_proc.append((texto_md, tam, bold, cor, fonte_dom, bbox_linha))
            if fonte_dom:
                fontes_bloco[fonte_dom] += len(texto_md)

    if not linhas_proc:
        return []

    tam_bloco = max(l[1] for l in linhas_proc)
    cor_hex = _int_para_hex(linhas_proc[0][3])
    familia = _detectar_familia_fonte(fontes_bloco.most_common(1)[0][0] if fontes_bloco else "")
    alinhamento = _estimar_alinhamento(bbox_bloco, largura_pagina)

    texto_unido_limpo = " ".join(_limpar_marcadores_md(l[0]) for l in linhas_proc)
    todo_negrito = all(l[2] for l in linhas_proc)
    cor_destaque = any(l[3] not in (0, 0x111111, 0x222222, 0x333333) for l in linhas_proc)
    eh_curto = len(texto_unido_limpo) <= 130 and not texto_unido_limpo.endswith(".")

    if tam_bloco >= tamanho_corpo + 5.0 and len(texto_unido_limpo) <= 120:
        return [(f"# {texto_unido_limpo}", tam_bloco, familia, cor_hex, alinhamento, bbox_bloco)]
    if (tam_bloco >= tamanho_corpo + 1.5 or (todo_negrito and cor_destaque)) and eh_curto:
        prefixo = "###" if REGEX_SUBSECAO_NUMERADA.match(texto_unido_limpo) else "##"
        return [(f"{prefixo} {texto_unido_limpo}", tam_bloco, familia, cor_hex, alinhamento, bbox_bloco)]
    if REGEX_SUBSECAO_NUMERADA.match(texto_unido_limpo) and todo_negrito and eh_curto:
        return [(f"### {texto_unido_limpo}", tam_bloco, familia, cor_hex, alinhamento, bbox_bloco)]
    if REGEX_SECAO_NUMERADA.match(texto_unido_limpo) and todo_negrito and eh_curto:
        return [(f"## {texto_unido_limpo}", tam_bloco, familia, cor_hex, alinhamento, bbox_bloco)]

    # Verifica se há itens de lista para segmentar cada item em um bloco individual
    contem_lista = any(_linha_inicia_item_lista(_limpar_marcadores_md(l[0])) for l in linhas_proc)
    if not contem_lista:
        acumulador = ""
        for texto_md, _, _, _, _, _ in linhas_proc:
            if acumulador.endswith("-") and not acumulador.endswith(" -"):
                acumulador = acumulador[:-1] + texto_md
            elif acumulador:
                acumulador = f"{acumulador} {texto_md}"
            else:
                acumulador = texto_md
        return [(acumulador.strip(), tam_bloco, familia, cor_hex, alinhamento, bbox_bloco)]

    # Segmenta itens de lista (1., 2., •, a), b)) em blocos individuais com bbox próprio
    grupos_itens: list[tuple[str, list[list[float]], float, str, str]] = []
    acumulador = ""
    bboxes_item: list[list[float]] = []
    tam_item = tam_bloco
    cor_item = cor_hex
    familia_item = familia

    def _fechar_item() -> None:
        nonlocal acumulador, bboxes_item
        if acumulador.strip() and bboxes_item:
            grupos_itens.append(
                (acumulador.strip(), list(bboxes_item), tam_item, familia_item, cor_item)
            )
        acumulador = ""
        bboxes_item = []

    for texto_md, tam, _, cor, fonte_dom, bbox_linha in linhas_proc:
        sem_md = _limpar_marcadores_md(texto_md)

        if REGEX_BULLET.match(sem_md):
            _fechar_item()
            corpo_item = re.sub(
                r"^(?:\*{1,3})?(?:[•◦▪▫]\s*|[–—\-]\s+)(?:\*{1,3})?", "", texto_md
            ).strip()
            acumulador = f"- {corpo_item}"
            bboxes_item = [bbox_linha]
            tam_item = tam
            cor_item = _int_para_hex(cor)
            familia_item = _detectar_familia_fonte(fonte_dom) if fonte_dom else familia
        elif REGEX_LISTA_NUMERADA.match(sem_md):
            _fechar_item()
            acumulador = texto_md
            bboxes_item = [bbox_linha]
            tam_item = tam
            cor_item = _int_para_hex(cor)
            familia_item = _detectar_familia_fonte(fonte_dom) if fonte_dom else familia
        elif REGEX_LISTA_LETRADA.match(sem_md):
            _fechar_item()
            acumulador = f"- {texto_md}"
            bboxes_item = [bbox_linha]
            tam_item = tam
            cor_item = _int_para_hex(cor)
            familia_item = _detectar_familia_fonte(fonte_dom) if fonte_dom else familia
        else:
            if acumulador.endswith("-") and not acumulador.endswith(" -"):
                acumulador = acumulador[:-1] + texto_md
            elif acumulador:
                acumulador = f"{acumulador} {texto_md}"
            else:
                acumulador = texto_md
            bboxes_item.append(bbox_linha)

    _fechar_item()

    resultado: list[tuple[str, float, str, str, str, list[float]]] = []
    for texto_item, lista_bboxes, t_item, fam_item, c_item in grupos_itens:
        bbox_item = _unir_bboxes(lista_bboxes)
        align_item = _estimar_alinhamento(bbox_item, largura_pagina)
        resultado.append((texto_item, t_item, fam_item, c_item, align_item, bbox_item))
    return resultado



def _extrair_tabelas_pagina(
    pagina: fitz.Page,
) -> list[tuple[list[float], str, bool]]:
    """
    Detecta tabelas estruturadas na página via `page.find_tables()` (RF-06).
    Retorna lista de tuplas `(bbox, markdown_gfm, read_only)`:
    - Tabelas simples (>= 2 colunas e >= 2 linhas) são convertidas em Markdown GFM editável.
    - Tabelas com células mescladas complexas (muitos `None` consecutivos) recebem
      `read_only=True` para permanecerem intactas no PDF original sem corrupção (RN-06.3).
    """
    resultados: list[tuple[list[float], str, bool]] = []
    try:
        finder = pagina.find_tables()
        tabelas = getattr(finder, "tables", None) or []
    except Exception:
        return []

    for tabela in tabelas:
        try:
            linhas_brutas = tabela.extract()
            if not linhas_brutas or len(linhas_brutas) < 2:
                continue
            num_cols = max((len(r) for r in linhas_brutas if r), default=0)
            if num_cols < 2:
                continue

            bbox = [round(float(v), 2) for v in tabela.bbox[:4]]
            # Ignora retângulos minúsculos ou falsos positivos sem conteúdo textual real
            if (bbox[2] - bbox[0]) < 80.0 or (bbox[3] - bbox[1]) < 24.0:
                continue

            total_celulas = sum(len(r) for r in linhas_brutas)
            celulas_none = sum(1 for r in linhas_brutas for c in r if c is None)
            celulas_texto = sum(
                1 for r in linhas_brutas for c in r if c is not None and str(c).strip()
            )
            if celulas_texto < 3:
                continue

            # Heurística RN-06.3: presença relevante de células mescladas (`None`) => somente leitura
            eh_complexa = total_celulas > 0 and (celulas_none / total_celulas) >= 0.2

            linhas_md: list[str] = []
            for idx_linha, linha in enumerate(linhas_brutas):
                celulas_limpas = [
                    _sanitizar_texto_extraido(str(c or ""))
                    .replace("\n", " ")
                    .replace("|", "\\|")
                    .strip()
                    for c in linha
                ]
                while len(celulas_limpas) < num_cols:
                    celulas_limpas.append("")
                linhas_md.append("| " + " | ".join(celulas_limpas) + " |")
                if idx_linha == 0:
                    linhas_md.append("| " + " | ".join(["---"] * num_cols) + " |")

            resultados.append((bbox, "\n".join(linhas_md), eh_complexa))
        except Exception:
            continue

    return resultados


def _bbox_dentro_de_tabela(bbox: list[float], bboxes_tabelas: list[list[float]]) -> bool:
    """Verifica se o centro de um bloco de texto cai dentro de uma tabela já extraída."""
    if not bboxes_tabelas or len(bbox) < 4:
        return False
    cx = (bbox[0] + bbox[2]) / 2.0
    cy = (bbox[1] + bbox[3]) / 2.0
    for tb in bboxes_tabelas:
        if (tb[0] - 4.0) <= cx <= (tb[2] + 4.0) and (tb[1] - 4.0) <= cy <= (tb[3] + 4.0):
            return True
    return False


def processar_pdf(
    conteudo_bytes: bytes,
    filename: str,
    ocr_mode: str = "auto",
    ocr_lang: str = "por+eng",
) -> ParsePdfResponse:
    """
    Extrai o PDF em Markdown estruturado com marcadores de bloco (`<!-- block:pX-bY -->`)
    e metadados espaciais (`blocks`), permitindo Patching In-Place 100% fiel na exportação.
    - Normaliza ligaduras via NFKC.
    - Detecta páginas escaneadas (< 20 caracteres nativos) ou com ToUnicode CMap corrompido
      e aciona OCR automaticamente por página quando `ocr_mode="auto"`.
    """
    doc = fitz.open(stream=conteudo_bytes, filetype="pdf")
    if doc.is_encrypted:
        doc.close()
        raise ValueError("ENCRYPTED_PDF")

    tamanho_corpo = _calcular_tamanho_fonte_corpo(doc)
    partes_paginas: list[str] = []
    assets: list[AssetImagem] = []
    blocos_layout: list[BlocoLayout] = []
    paginas_ocr: list[int] = []
    avisos: list[str] = []
    contador_imagens = 0

    for numero_pagina, pagina in enumerate(doc, start=1):
        largura_pagina = float(pagina.rect.width)
        altura_pagina = float(pagina.rect.height)
        texto_bruto = _sanitizar_texto_extraido(pagina.get_text("text")).strip()
        encoding_corrompido = _detectar_encoding_corrompido(texto_bruto)
        precisa_ocr = ocr_mode == "force" or (
            ocr_mode == "auto"
            and (len(texto_bruto) < LIMIAR_TEXTO_NATIVO or encoding_corrompido)
        )

        elementos_ordenados: list[tuple[float, str]] = []

        if precisa_ocr:
            texto_ocr = _sanitizar_texto_extraido(executar_ocr_pagina(pagina, idioma=ocr_lang))
            paginas_ocr.append(numero_pagina)
            if encoding_corrompido and len(texto_bruto) >= LIMIAR_TEXTO_NATIVO:
                avisos.append(
                    f"A página {numero_pagina} apresentou caracteres com encoding corrompido (CMap) e foi reprocessada via OCR ({ocr_lang})."
                )
            else:
                avisos.append(
                    f"A página {numero_pagina} foi processada via OCR ({ocr_lang})."
                )
            bloco_id = f"p{numero_pagina}-b1"
            blocos_layout.append(
                BlocoLayout(
                    id=bloco_id,
                    page=numero_pagina,
                    bbox=[36.0, 36.0, largura_pagina - 36.0, altura_pagina - 36.0],
                    font_size=tamanho_corpo,
                    font_family="sans-serif",
                    color="#111111",
                    align="left",
                    original_markdown=texto_ocr,
                )
            )
            elementos_ordenados.append((0.0, f"<!-- block:{bloco_id} -->\n{texto_ocr}"))
        else:
            dados_pagina = pagina.get_text("dict")
            indice_bloco = 0
            tabelas_pagina = _extrair_tabelas_pagina(pagina)
            bboxes_tabelas = [t[0] for t in tabelas_pagina]

            for bbox_tab, md_tab, som_leitura in tabelas_pagina:
                indice_bloco += 1
                bloco_id = f"p{numero_pagina}-b{indice_bloco}"
                blocos_layout.append(
                    BlocoLayout(
                        id=bloco_id,
                        page=numero_pagina,
                        bbox=bbox_tab,
                        font_size=max(9.0, tamanho_corpo - 1.0),
                        font_family="sans-serif",
                        color="#111111",
                        align="left",
                        original_markdown=md_tab,
                        block_type="table",
                        read_only=som_leitura,
                    )
                )
                elementos_ordenados.append((bbox_tab[1], f"<!-- block:{bloco_id} -->\n{md_tab}"))

            for bloco_bruto in dados_pagina.get("blocks", []):
                if bloco_bruto.get("type") != 0:
                    continue
                for bloco in _separar_bloco_por_colunas(bloco_bruto):
                    itens_convertidos = _converter_bloco_texto(
                        bloco, tamanho_corpo, largura_pagina
                    )
                    for md_bloco, tam, familia, cor_hex, align, bbox in itens_convertidos:
                        if not md_bloco or _bbox_dentro_de_tabela(bbox, bboxes_tabelas):
                            continue

                        # Ignora cabeçalhos/rodapés fixos nas margens extremas no modo multi-página
                        # para que fiquem intactos no PDF original sem poluir o editor Markdown
                        if len(doc) > 1 and (
                            bbox[3] < altura_pagina * 0.065 or bbox[1] > altura_pagina * 0.935
                        ):
                            continue

                        indice_bloco += 1
                        bloco_id = f"p{numero_pagina}-b{indice_bloco}"
                        blocos_layout.append(
                            BlocoLayout(
                                id=bloco_id,
                                page=numero_pagina,
                                bbox=bbox,
                                font_size=tam,
                                font_family=familia,
                                color=cor_hex,
                                align=align,
                                original_markdown=md_bloco,
                            )
                        )
                        elementos_ordenados.append((bbox[1], f"<!-- block:{bloco_id} -->\n{md_bloco}"))

        # Imagens embutidas aparecem no preview em tempo real, mas permanecem intactas no PDF original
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

            retangulos = pagina.get_image_rects(xref)
            y0_img = float(retangulos[0].y0) if retangulos else 9999.0
            elementos_ordenados.append((y0_img, f"![Figura {contador_imagens}](asset://{asset_id})"))

        elementos_ordenados.sort(key=lambda item: item[0])
        conteudo_pagina = "\n\n".join(el[1] for el in elementos_ordenados if el[1].strip())
        if conteudo_pagina:
            partes_paginas.append(conteudo_pagina)

    total_paginas = len(doc)
    doc.close()

    markdown_final = "\n\n".join(partes_paginas).strip() + "\n"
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
        blocks=blocos_layout,
    )
