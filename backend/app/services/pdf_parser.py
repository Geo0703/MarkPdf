import base64
from collections import Counter
import re
import fitz  # PyMuPDF
from app.schemas.pdf_schemas import AssetImagem, ParsePdfResponse, SecaoDocumento
from app.services.ocr_service import executar_ocr_pagina

# Limiar mínimo de caracteres para considerar que a página possui texto nativo
LIMIAR_TEXTO_NATIVO = 20

# Padrões comuns de marcadores de lista em PDFs exportados do Word/Google Docs
REGEX_BULLET = re.compile(r"^(?:[•◦▪▫–—\-]|o\s+)\s*(.+)$")
REGEX_SUBSECAO_NUMERADA = re.compile(r"^\d+\.\d+\.?\s+.+$")
REGEX_SECAO_NUMERADA = re.compile(r"^\d+\.\s+[A-ZÁÉÍÓÚÂÊÔÃÕÇ].+$")


def extrair_secoes_markdown(markdown: str) -> list[SecaoDocumento]:
    """
    Mapeia todos os cabeçalhos (#, ##, ###) do Markdown com seus intervalos de linha.
    Essa estrutura alimenta o índice e o módulo de Skill IA (Fase 2).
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


def _calcular_tamanho_fonte_corpo(doc: fitz.Document) -> float:
    """
    Descobre o tamanho predominante da fonte de parágrafo (moda ponderada por caracteres)
    para distinguir automaticamente títulos, subtítulos e texto comum em qualquer PDF.
    """
    contagem: Counter[float] = Counter()
    for pagina in doc:
        dados = pagina.get_text("dict")
        for bloco in dados.get("blocks", []):
            if bloco.get("type") != 0:
                continue
            for linha in bloco.get("lines", []):
                for span in linha.get("spans", []):
                    texto = span.get("text", "").strip()
                    if texto:
                        tamanho = round(float(span.get("size", 11.0)), 1)
                        contagem[tamanho] += len(texto)

    if not contagem:
        return 11.0
    return contagem.most_common(1)[0][0]


def _span_eh_negrito(span: dict) -> bool:
    """Verifica se um span do PyMuPDF está em negrito via flags ou nome da fonte."""
    flags = int(span.get("flags", 0))
    fonte = str(span.get("font", "")).lower()
    return bool(flags & 16) or "bold" in fonte or "black" in fonte or "semibold" in fonte


def _span_eh_italico(span: dict) -> bool:
    """Verifica se um span do PyMuPDF está em itálico."""
    flags = int(span.get("flags", 0))
    fonte = str(span.get("font", "")).lower()
    return bool(flags & 2) or "italic" in fonte or "oblique" in fonte


def _formatar_linha_com_estilos(linha_dict: dict) -> tuple[str, float, bool, int]:
    """
    Reconstrói uma linha preservando negrito (**texto**) e itálico (*texto*),
    agrupando spans adjacentes de mesmo estilo para gerar Markdown limpo.
    Retorna: (texto_formatado, tamanho_max_fonte, toda_em_negrito, cor_predominante).
    """
    segmentos: list[tuple[str, bool, bool]] = []
    tamanhos: list[float] = []
    cores: list[int] = []
    negritos = 0
    total_chars = 0

    for span in linha_dict.get("spans", []):
        texto = span.get("text", "")
        if not texto:
            continue

        eh_bold = _span_eh_negrito(span)
        eh_italic = _span_eh_italico(span)
        chars_uteis = len(texto.strip())

        if chars_uteis > 0:
            tamanhos.append(round(float(span.get("size", 11.0)), 1))
            cores.append(int(span.get("color", 0)))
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
    return texto_final, tamanho_max, toda_negrito, cor_principal


def _limpar_marcadores_md(texto: str) -> str:
    """Remove ** e * ao promover uma linha inteira para cabeçalho (#, ##, ###)."""
    return texto.replace("***", "").replace("**", "").replace("*", "").strip()


def _converter_bloco_texto_para_markdown(bloco: dict, tamanho_corpo: float) -> str:
    """
    Converte um bloco de texto do PyMuPDF preservando:
    - Títulos (#, ##, ###) por tamanho de fonte, cor destacada e numeração de seção;
    - Listas com marcadores (•, o, -) e listas alfabéticas (a), b));
    - Parágrafos contínuos (juntando quebras de linha artificiais do PDF).
    """
    linhas_raw = bloco.get("lines", [])
    if not linhas_raw:
        return ""

    linhas_processadas: list[tuple[str, float, bool, int]] = []
    for linha_dict in linhas_raw:
        texto_md, tam, bold, cor = _formatar_linha_com_estilos(linha_dict)
        if texto_md:
            linhas_processadas.append((texto_md, tam, bold, cor))

    if not linhas_processadas:
        return ""

    texto_unido_limpo = " ".join(_limpar_marcadores_md(l[0]) for l in linhas_processadas)
    tam_bloco = max(l[1] for l in linhas_processadas)
    todo_negrito = all(l[2] for l in linhas_processadas)
    cor_destaque = any(l[3] not in (0, 0x111111, 0x222222, 0x333333) for l in linhas_processadas)

    eh_curto = len(texto_unido_limpo) <= 130 and not texto_unido_limpo.endswith(".")
    if tam_bloco >= tamanho_corpo + 5.0 and len(texto_unido_limpo) <= 120:
        return f"# {texto_unido_limpo}"
    if (tam_bloco >= tamanho_corpo + 1.5 or (todo_negrito and cor_destaque)) and eh_curto:
        if REGEX_SUBSECAO_NUMERADA.match(texto_unido_limpo):
            return f"### {texto_unido_limpo}"
        return f"## {texto_unido_limpo}"
    if REGEX_SUBSECAO_NUMERADA.match(texto_unido_limpo) and todo_negrito and eh_curto:
        return f"### {texto_unido_limpo}"
    if REGEX_SECAO_NUMERADA.match(texto_unido_limpo) and todo_negrito and eh_curto:
        return f"## {texto_unido_limpo}"
    if todo_negrito and len(linhas_processadas) == 1 and eh_curto and not REGEX_BULLET.match(texto_unido_limpo):
        return f"### {texto_unido_limpo}"

    itens_saida: list[str] = []
    acumulador = ""

    for texto_md, _, _, _ in linhas_processadas:
        sem_md = _limpar_marcadores_md(texto_md)
        match_bullet = REGEX_BULLET.match(sem_md)

        if match_bullet:
            if acumulador:
                itens_saida.append(acumulador.strip())
                acumulador = ""
            corpo_item = re.sub(r"^(?:\*{1,3})?(?:[•◦▪▫–—\-]|o\s+)\s*(?:\*{1,3})?", "", texto_md).strip()
            acumulador = f"- {corpo_item}"
        elif re.match(r"^[a-z]\)\s+", sem_md):
            if acumulador:
                itens_saida.append(acumulador.strip())
                acumulador = ""
            acumulador = f"- {texto_md}"
        else:
            if acumulador.endswith("-") and not acumulador.endswith(" -"):
                acumulador = acumulador[:-1] + texto_md
            elif acumulador:
                acumulador = f"{acumulador} {texto_md}"
            else:
                acumulador = texto_md

    if acumulador:
        itens_saida.append(acumulador.strip())

    return "\n".join(itens_saida)


def processar_pdf(
    conteudo_bytes: bytes,
    filename: str,
    ocr_mode: str = "auto",
    ocr_lang: str = "por+eng",
) -> ParsePdfResponse:
    """
    Converte um PDF em Markdown estruturado preservando títulos, negrito/itálico,
    parágrafos, listas e posição vertical das imagens embutidas, com fallback OCR.
    """
    doc = fitz.open(stream=conteudo_bytes, filetype="pdf")
    if doc.is_encrypted:
        doc.close()
        raise ValueError("ENCRYPTED_PDF")

    tamanho_corpo = _calcular_tamanho_fonte_corpo(doc)
    partes_paginas: list[str] = []
    assets: list[AssetImagem] = []
    paginas_ocr: list[int] = []
    avisos: list[str] = []
    contador_imagens = 0

    for numero_pagina, pagina in enumerate(doc, start=1):
        texto_bruto = pagina.get_text("text").strip()
        precisa_ocr = ocr_mode == "force" or (
            ocr_mode == "auto" and len(texto_bruto) < LIMIAR_TEXTO_NATIVO
        )

        elementos_ordenados: list[tuple[float, str]] = []

        if precisa_ocr:
            texto_ocr = executar_ocr_pagina(pagina, idioma=ocr_lang)
            paginas_ocr.append(numero_pagina)
            avisos.append(
                f"A página {numero_pagina} foi processada via OCR ({ocr_lang})."
            )
            elementos_ordenados.append((0.0, texto_ocr))
        else:
            dados_pagina = pagina.get_text("dict")
            for bloco in dados_pagina.get("blocks", []):
                if bloco.get("type") != 0:
                    continue
                md_bloco = _converter_bloco_texto_para_markdown(bloco, tamanho_corpo)
                if md_bloco:
                    y0 = float(bloco.get("bbox", [0, 0, 0, 0])[1])
                    elementos_ordenados.append((y0, md_bloco))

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

    markdown_final = "\n\n---\n\n".join(partes_paginas).strip() + "\n"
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
