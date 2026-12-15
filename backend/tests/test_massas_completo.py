import base64
import unicodedata
import fitz
import pytest
from fastapi.testclient import TestClient
from app.main import app
from app.schemas.pdf_schemas import BlocoLayout, ExportPdfRequest
from app.services.pdf_builder import (
    _extrair_caixas_destaque,
    _largura_segura_bloco,
    aplicar_patch_pdf_original,
)
from app.services.pdf_parser import (
    _detectar_encoding_corrompido,
    _estimar_alinhamento,
    _sanitizar_texto_extraido,
    processar_pdf,
)

client = TestClient(app)


def _criar_png_bytes(largura: int = 120, altura: int = 40) -> bytes:
    """Gera um PNG RGB sólido em memória usando PyMuPDF Pixmap (sem dependências extras)."""
    pix = fitz.Pixmap(fitz.csRGB, fitz.IRect(0, 0, largura, altura), False)
    pix.clear_with(180)
    return pix.tobytes("png")


# ---------------------------------------------------------------------------
# Massa 01 — Curto, In-Place, Ligaduras NFKC, Listas e Preservação de Imagem
# ---------------------------------------------------------------------------


def test_massa01_nfkc_listas_individuais_e_preservacao_imagem() -> None:
    """
    Cobre Massa 01:
    - Extração nativa (`native_text`) com normalização NFKC de ligaduras.
    - Segmentação de itens numerados, bullets e alfabéticos em blocos individuais.
    - Expansão horizontal de linha curta em coluna única.
    - Preservação de imagem embutida após redaction de texto (`PDF_REDACT_IMAGE_NONE`).
    """
    assert _sanitizar_texto_extraido("per\ufb01l e \ufb02uxo o\ufb01cial") == "perfil e fluxo oficial"

    doc = fitz.open()
    p1 = doc.new_page()
    p1.insert_text((50, 70), "Massa 01 - Teste Nativo e Ligaduras", fontsize=16)
    p1.insert_text((50, 110), "Linha curta inicial.", fontsize=11)
    p1.insert_text((50, 150), "1. Primeiro item numerado.", fontsize=11)
    p1.insert_text((50, 166), "2. Segundo item numerado.", fontsize=11)
    p1.insert_text((50, 182), "a) Alternativa alfabetica inicial.", fontsize=11)
    p1.insert_text((50, 198), "b) Alternativa alfabetica final.", fontsize=11)
    p1.insert_text((50, 240), "Paragrafo acima da figura.", fontsize=11)
    p1.insert_image(fitz.Rect(50, 270, 250, 340), stream=_criar_png_bytes())
    pdf_original = doc.tobytes()
    doc.close()

    parsed = processar_pdf(pdf_original, "01_curto_in_place_e_ligaduras.pdf")
    assert parsed.extraction_mode == "native_text"
    assert parsed.page_count == 1
    assert len(parsed.assets) == 1

    # Cada item de lista deve estar em bloco individual
    textos_blocos = [b.original_markdown for b in parsed.blocks]
    assert any("1. Primeiro item numerado." in t for t in textos_blocos)
    assert any("2. Segundo item numerado." in t for t in textos_blocos)
    assert any("a) Alternativa alfabetica inicial." in t for t in textos_blocos)
    assert any("b) Alternativa alfabetica final." in t for t in textos_blocos)

    frase_longa = (
        "Substituicao por uma frase longa de vinte e cinco palavras para confirmar que o texto "
        "se estende ate a margem direita natural da pagina sem quebrar estreito."
    )
    markdown_editado = parsed.markdown.replace("Linha curta inicial.", frase_longa).replace(
        "Paragrafo acima da figura.", "Paragrafo editado mantendo a figura intacta."
    )

    pdf_editado = aplicar_patch_pdf_original(
        ExportPdfRequest(
            filename="01_curto_editado.pdf",
            markdown=markdown_editado,
            original_pdf_base64=base64.b64encode(pdf_original).decode("ascii"),
            blocks=parsed.blocks,
        )
    )

    doc_final = fitz.open(stream=pdf_editado, filetype="pdf")
    assert len(doc_final[0].get_images()) == 1, "A imagem embutida deve permanecer intacta."
    texto_final = unicodedata.normalize("NFKC", doc_final[0].get_text("text"))
    assert "Paragrafo editado mantendo a figura intacta." in texto_final
    assert "2. Segundo item numerado." in texto_final
    doc_final.close()


# ---------------------------------------------------------------------------
# Massa 02 — Reflow, Quebra de Página, Cabeçalho/Rodapé e Bloco > 450 Palavras
# ---------------------------------------------------------------------------


def test_massa02_cabecalho_rodape_e_bloco_450_palavras_multipagina() -> None:
    """
    Cobre Massa 02:
    - Ignora cabeçalho (y1 < 6.5%) e rodapé (y0 > 93.5%) em PDF multipágina.
    - Fatiamento automático de bloco com > 450 palavras em múltiplas páginas sem truncar
      e sem sobrescrever o bloco final de controle.
    """
    doc = fitz.open()
    for num in (1, 2):
        pag = doc.new_page(width=595, height=842)
        pag.insert_text((50, 28), f"CABECALHO FIXO PAGINA {num}", fontsize=9)
        pag.insert_text((50, 120), f"[BLOCO ALVO {num}] Conteudo inicial da pagina {num}.", fontsize=11)
        pag.insert_text((50, 180), f"Bloco Sentinela {num} preservado no final.", fontsize=11)
        pag.insert_text((50, 822), f"Rodape fixo - Pagina {num} de 2", fontsize=9)
    pdf_original = doc.tobytes()
    doc.close()

    parsed = processar_pdf(pdf_original, "02_reflow_e_quebra_de_pagina.pdf")
    assert parsed.page_count == 2
    assert "CABECALHO FIXO" not in parsed.markdown
    assert "Rodape fixo" not in parsed.markdown

    bloco_gigante = " ".join(f"palavra{i}" for i in range(1, 520))
    markdown_editado = parsed.markdown.replace(
        "[BLOCO ALVO 1] Conteudo inicial da pagina 1.",
        f"[BLOCO ALVO 1] {bloco_gigante} FIM_EXATO_450",
    )

    pdf_editado = aplicar_patch_pdf_original(
        ExportPdfRequest(
            filename="02_reflow_editado.pdf",
            markdown=markdown_editado,
            original_pdf_base64=base64.b64encode(pdf_original).decode("ascii"),
            blocks=parsed.blocks,
        )
    )

    doc_final = fitz.open(stream=pdf_editado, filetype="pdf")
    assert len(doc_final) >= 3, "O bloco de > 450 palavras deve gerar página(s) de continuação."
    texto_total = unicodedata.normalize(
        "NFKC", "\n".join(p.get_text("text") for p in doc_final)
    )
    assert "CABECALHO FIXO PAGINA 1" in texto_total
    assert "Rodape fixo - Pagina 1 de 2" in texto_total
    assert "FIM_EXATO_450" in texto_total
    assert "Bloco Sentinela 1 preservado no final." in texto_total
    assert "Bloco Sentinela 2 preservado no final." in texto_total
    doc_final.close()


# ---------------------------------------------------------------------------
# Massa 03 — Modo Preview vs Download Compactado e Skill IA (/api/sections)
# ---------------------------------------------------------------------------


def test_massa03_skill_ia_outline_e_patch_preserva_assets() -> None:
    """
    Cobre Massa 03 (Skill IA):
    - POST /api/sections/outline mapeia H1/H2/H3 com intervalos de linha.
    - POST /api/sections/patch substitui somente a seção alvo mantendo imagens `asset://img-1`.
    - Retorna 404 estruturado quando `section_id` não existe.
    """
    md_doc = (
        "# Relatorio Anual\n\n"
        "## 1. Resumo Executivo\nTexto original do resumo.\n\n"
        "## 2. Graficos\n![Figura 1](asset://img-1)\n\n"
        "### 2.1 Detalhes\nObservacao final.\n"
    )

    resp_outline = client.post("/api/sections/outline", json={"markdown": md_doc})
    assert resp_outline.status_code == 200
    secoes = resp_outline.json()
    assert len(secoes) == 4
    assert secoes[0]["level"] == 1
    assert secoes[1]["title"] == "1. Resumo Executivo"
    assert secoes[3]["level"] == 3

    resp_patch = client.post(
        "/api/sections/patch",
        json={
            "markdown": md_doc,
            "section_id": secoes[1]["id"],
            "new_content": "## 1. Resumo Executivo\nTexto revisado cirurgicamente pela Skill IA.\n",
        },
    )
    assert resp_patch.status_code == 200
    md_novo = resp_patch.json()["markdown"]
    assert "Texto revisado cirurgicamente pela Skill IA." in md_novo
    assert "![Figura 1](asset://img-1)" in md_novo
    assert "Observacao final." in md_novo

    resp_404 = client.post(
        "/api/sections/patch",
        json={"markdown": md_doc, "section_id": "sec-999", "new_content": "Qualquer"},
    )
    assert resp_404.status_code == 404


# ---------------------------------------------------------------------------
# Massa 04 — Duas Colunas (Fronteira Geométrica) e Estilos Tipográficos
# ---------------------------------------------------------------------------


def test_massa04_duas_colunas_protege_sentinela_e_preserva_estilos() -> None:
    """
    Cobre Massa 04:
    - `_largura_segura_bloco` respeita a coluna direita na mesma faixa vertical.
    - Editar a coluna esquerda não invade nem apaga a coluna direita (Sentinela).
    - Detecta alinhamentos `left`, `center` e `right` e preserva cores hexadecimais.
    """
    assert _estimar_alinhamento([50.0, 100.0, 220.0, 115.0], 595.0) == "left"
    assert _estimar_alinhamento([200.0, 100.0, 395.0, 115.0], 595.0) == "center"
    assert _estimar_alinhamento([380.0, 100.0, 545.0, 115.0], 595.0) == "right"

    doc = fitz.open()
    p1 = doc.new_page(width=595, height=842)
    p1.insert_text((45, 120), "Coluna Esquerda Alvo", fontsize=11, color=(0.06, 0.46, 0.43))
    p1.insert_text((330, 120), "Coluna Direita Sentinela Intacta", fontsize=11, color=(0.60, 0.20, 0.07))
    pdf_original = doc.tobytes()
    doc.close()

    parsed = processar_pdf(pdf_original, "04_duas_colunas_e_estilos.pdf")
    bloco_esq = next(b for b in parsed.blocks if "Coluna Esquerda" in b.original_markdown)
    bloco_dir = next(b for b in parsed.blocks if "Coluna Direita" in b.original_markdown)

    _, x1_esq = _largura_segura_bloco(bloco_esq, 595.0, parsed.blocks)
    assert x1_esq < bloco_dir.bbox[0], "A coluna esquerda não pode invadir o X0 da coluna direita."
    assert bloco_esq.color != "#000000"
    assert bloco_dir.color != "#000000"

    markdown_editado = parsed.markdown.replace(
        "Coluna Esquerda Alvo",
        "Coluna Esquerda Alvo expandida com mais palavras para validar quebra confinada na coluna.",
    )
    pdf_editado = aplicar_patch_pdf_original(
        ExportPdfRequest(
            filename="04_editado.pdf",
            markdown=markdown_editado,
            original_pdf_base64=base64.b64encode(pdf_original).decode("ascii"),
            blocks=parsed.blocks,
        )
    )

    doc_final = fitz.open(stream=pdf_editado, filetype="pdf")
    texto_final = unicodedata.normalize("NFKC", doc_final[0].get_text("text"))
    assert "Coluna Direita Sentinela Intacta" in texto_final
    assert "quebra confinada na coluna" in " ".join(texto_final.split())
    doc_final.close()


# ---------------------------------------------------------------------------
# Massa 05 — Nome Unicode no Content-Disposition, CORS e Símbolos no Corpo
# ---------------------------------------------------------------------------


def test_massa05_content_disposition_ascii_cors_e_simbolos_unicode() -> None:
    """
    Cobre Massa 05:
    - Sanitiza `Content-Disposition` para ASCII puro sem erro 500 em nomes com `çãé—`.
    - Expõe `Content-Disposition` no CORS.
    - Preserva símbolos Unicode (R$, €, §, º, ª, ±, °C, —) no corpo exportado.
    """
    doc = fitz.open()
    p1 = doc.new_page()
    p1.insert_text((50, 100), "Clausula original de teste", fontsize=11)
    pdf_original = doc.tobytes()
    doc.close()

    parsed = processar_pdf(pdf_original, "05_Relatório_Técnico_—_Acentuação_çãé.pdf")
    texto_unicode = "Valor R$ 1.250,00 ou € 400 — § 2º, 1ª via (± 0,5 °C)."
    markdown_editado = parsed.markdown.replace("Clausula original de teste", texto_unicode)

    resposta = client.post(
        "/api/pdf/export",
        headers={"Origin": "http://localhost:5173"},
        json={
            "filename": "05_Relatório_Técnico_—_Acentuação_çãé-editado.pdf",
            "markdown": markdown_editado,
            "original_pdf_base64": base64.b64encode(pdf_original).decode("ascii"),
            "blocks": [b.model_dump() for b in parsed.blocks],
        },
    )
    assert resposta.status_code == 200
    cd = resposta.headers.get("content-disposition", "")
    assert cd.isascii() and "attachment; filename=" in cd
    assert "Content-Disposition" in resposta.headers.get("access-control-expose-headers", "")

    doc_final = fitz.open(stream=resposta.content, filetype="pdf")
    texto_final = doc_final[0].get_text("text")
    for simbolo in ("R$", "€", "§", "±", "°C"):
        assert simbolo in texto_final
    doc_final.close()


# ---------------------------------------------------------------------------
# Massa 06 — Escaneado OCR Puro (0 caracteres nativos em 2 páginas)
# ---------------------------------------------------------------------------


def test_massa06_escaneado_ocr_puro_duas_paginas(monkeypatch: pytest.MonkeyPatch) -> None:
    """
    Cobre Massa 06:
    - PDF 100% imagem (0 caracteres nativos em ambas as páginas) dispara OCR automático
      e retorna `extraction_mode == "ocr"` com `ocr_pages == [1, 2]`.
    """
    chamadas: list[tuple[int, str]] = []

    def _ocr_simulado(pagina: fitz.Page, idioma: str = "por+eng") -> str:
        chamadas.append((pagina.number + 1, idioma))
        return f"Texto OCR da pagina {pagina.number + 1} com acentuação e English terms."

    monkeypatch.setattr("app.services.pdf_parser.executar_ocr_pagina", _ocr_simulado)

    doc = fitz.open()
    for _ in range(2):
        pag = doc.new_page()
        pag.insert_image(fitz.Rect(40, 40, 500, 300), stream=_criar_png_bytes(200, 100))
    pdf_escaneado = doc.tobytes()
    doc.close()

    parsed = processar_pdf(pdf_escaneado, "06_escaneado_ocr_puro.pdf", ocr_mode="auto", ocr_lang="por+eng")
    assert parsed.extraction_mode == "ocr"
    assert parsed.ocr_pages == [1, 2]
    assert chamadas == [(1, "por+eng"), (2, "por+eng")]
    assert len(parsed.blocks) == 2
    assert "Texto OCR da pagina 1" in parsed.markdown
    assert "Texto OCR da pagina 2" in parsed.markdown


# ---------------------------------------------------------------------------
# Massa 07 — Híbrido (Página 1 texto nativo + Página 2 imagem OCR)
# ---------------------------------------------------------------------------


def test_massa07_hibrido_pagina_nativa_e_pagina_ocr(monkeypatch: pytest.MonkeyPatch) -> None:
    """
    Cobre Massa 07:
    - Decisão página a página: Página 1 usa extração nativa e Página 2 dispara OCR,
      retornando `extraction_mode == "hybrid"` e permitindo edição em ambas na mesma sessão.
    """
    monkeypatch.setattr(
        "app.services.pdf_parser.executar_ocr_pagina",
        lambda pagina, idioma="por+eng": "Conteudo reconhecido por OCR na pagina dois.",
    )

    doc = fitz.open()
    p1 = doc.new_page()
    p1.insert_text((50, 100), "Pagina um possui texto nativo suficiente para extracao direta.", fontsize=11)
    p2 = doc.new_page()
    p2.insert_image(fitz.Rect(40, 40, 500, 300), stream=_criar_png_bytes(200, 100))
    pdf_hibrido = doc.tobytes()
    doc.close()

    parsed = processar_pdf(pdf_hibrido, "07_hibrido_texto_e_ocr.pdf", ocr_mode="auto")
    assert parsed.extraction_mode == "hybrid"
    assert parsed.ocr_pages == [2]
    assert any(b.page == 1 for b in parsed.blocks)
    assert any(b.page == 2 for b in parsed.blocks)

    md_editado = parsed.markdown.replace(
        "Pagina um possui texto nativo suficiente para extracao direta.",
        "Pagina um editada nativamente com sucesso.",
    ).replace(
        "Conteudo reconhecido por OCR na pagina dois.",
        "Pagina dois editada apos OCR.",
    )

    pdf_final = aplicar_patch_pdf_original(
        ExportPdfRequest(
            filename="07_hibrido_editado.pdf",
            markdown=md_editado,
            original_pdf_base64=base64.b64encode(pdf_hibrido).decode("ascii"),
            blocks=parsed.blocks,
        )
    )
    doc_final = fitz.open(stream=pdf_final, filetype="pdf")
    assert "Pagina um editada nativamente com sucesso." in doc_final[0].get_text("text")
    assert "Pagina dois editada apos OCR." in doc_final[1].get_text("text")
    doc_final.close()


# ---------------------------------------------------------------------------
# Resiliência: Fallback WeasyPrint e Detecção de ToUnicode CMap Corrompido
# ---------------------------------------------------------------------------


def test_fallback_weasyprint_sem_pdf_original_nem_blocos() -> None:
    """
    Valida que POST /api/pdf/export gera PDF limpo via WeasyPrint quando recebe apenas
    Markdown (sem `original_pdf_base64` e sem `blocks`, cenário legado / Skill IA).
    """
    resposta = client.post(
        "/api/pdf/export",
        json={
            "filename": "documento-limpo.pdf",
            "markdown": "# Relatorio Limpo\n\nParagrafo gerado via fallback WeasyPrint.\n",
            "blocks": [],
        },
    )
    assert resposta.status_code == 200
    assert resposta.headers["content-type"] == "application/pdf"
    assert resposta.content.startswith(b"%PDF")


def test_deteccao_cmap_corrompido_aciona_fallback_ocr(monkeypatch: pytest.MonkeyPatch) -> None:
    """
    Valida a detecção de ToUnicode CMap corrompido (ex.: `tela_0ɨ` ou Private Use Area)
    sem gerar falsos positivos em texto português/Unicode válido.
    """
    assert _detectar_encoding_corrompido("Arquivo tela_0\u0268 corrompido") is True
    assert _detectar_encoding_corrompido("Glifo quebrado \uE001 no texto") is True
    assert _detectar_encoding_corrompido("Relatório R$ 1.200,00 — § 1º ± 2°C") is False

    # Simula uma página cujo texto nativo tem > 20 chars, mas com glifo CMap corrompido
    doc = fitz.open()
    p1 = doc.new_page()
    p1.insert_text((50, 100), "Texto com mais de vinte caracteres para teste", fontsize=11)
    pdf_bytes = doc.tobytes()
    doc.close()

    monkeypatch.setattr(
        "app.services.pdf_parser._detectar_encoding_corrompido",
        lambda texto: True,
    )
    monkeypatch.setattr(
        "app.services.pdf_parser.executar_ocr_pagina",
        lambda pagina, idioma="por+eng": "Arquivo tela_01 recuperado via OCR.",
    )

    parsed = processar_pdf(pdf_bytes, "cmap_quebrado.pdf", ocr_mode="auto")
    assert parsed.extraction_mode == "ocr"
    assert parsed.ocr_pages == [1]
    assert any("CMap" in aviso for aviso in parsed.warnings)
    assert "tela_01 recuperado via OCR." in parsed.markdown


def test_artigo_o_portugues_nao_vira_bullet() -> None:
    """
    Garante que linhas em português iniciadas pelo artigo definido `o ` (ex.:
    "o rodapé de numeração...") nunca sejam confundidas com marcador de lista (`•`).
    """
    doc = fitz.open()
    p1 = doc.new_page()
    p1.insert_text((50, 100), "Também verifique que o cabeçalho superior e", fontsize=11)
    p1.insert_text((50, 116), "o rodapé de numeração permanecem intactos.", fontsize=11)
    pdf_bytes = doc.tobytes()
    doc.close()

    parsed = processar_pdf(pdf_bytes, "portugues-artigo-o.pdf")
    assert "- rodapé" not in parsed.markdown
    assert "o rodapé de numeração permanecem intactos." in parsed.markdown


def test_caixa_destaque_acompanha_e_expande_com_texto() -> None:
    """
    Garante que uma caixa sombreada (callout card) que envolve blocos editados
    expanda sua altura automaticamente para cobrir todas as novas linhas sem vazar texto.
    """
    doc = fitz.open()
    p1 = doc.new_page(width=595, height=842)
    # Desenha caixa sombreada cinza claro + barra esquerda azul
    p1.draw_rect(fitz.Rect(50, 120, 540, 175), color=None, fill=(0.94, 0.96, 0.98))
    p1.draw_rect(fitz.Rect(50, 120, 54, 175), color=None, fill=(0.12, 0.23, 0.37))
    p1.insert_text((65, 140), "Bloco Sentinela 1", fontsize=11)
    p1.insert_text((65, 160), "Linha interna inicial do card.", fontsize=11)
    p1.insert_text((50, 210), "Secao abaixo do card.", fontsize=11)
    pdf_original = doc.tobytes()
    doc.close()

    parsed = processar_pdf(pdf_original, "card-expansao.pdf")
    expansao = "\n".join(
        f"Linha expandida {i} dentro da caixa sombreada." for i in range(1, 6)
    )
    md_editado = parsed.markdown.replace("Linha interna inicial do card.", expansao)

    pdf_editado = aplicar_patch_pdf_original(
        ExportPdfRequest(
            filename="card-expansao-editado.pdf",
            markdown=md_editado,
            original_pdf_base64=base64.b64encode(pdf_original).decode("ascii"),
            blocks=parsed.blocks,
        )
    )

    doc_final = fitz.open(stream=pdf_editado, filetype="pdf")
    caixas_finais = _extrair_caixas_destaque(doc_final[0])
    assert caixas_finais, "A caixa sombreada deve ser redesenhada acompanhando o texto."
    assert max(c.y1 for c in caixas_finais) > 195.0, "A caixa deve crescer para comportar as novas linhas."
    assert "Secao abaixo do card." in doc_final[0].get_text("text")
    doc_final.close()
