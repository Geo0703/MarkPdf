import base64
import unicodedata
import fitz
from fastapi.testclient import TestClient
from app.main import app
from app.schemas.pdf_schemas import BlocoLayout, ExportPdfRequest
from app.services.pdf_builder import (
    _eh_continuacao_paragrafo,
    _extrair_linhas_divisorias_horizontais,
    _extrair_marcadores_vetoriais,
    _medir_altura_html,
    _montar_css_bloco,
    aplicar_patch_pdf_original,
)
from app.services.pdf_parser import processar_pdf

client = TestClient(app)


def test_healthcheck_retorna_ok() -> None:
    """Garante que o endpoint /api/health responde 200 e lista os serviços ativos."""
    resposta = client.get("/api/health")
    assert resposta.status_code == 200
    dados = resposta.json()
    assert dados["status"] == "ok"
    assert dados["services"]["pymupdf"] is True


def test_parse_rejeita_arquivo_nao_pdf() -> None:
    """Garante que uploads que não sejam .pdf sejam bloqueados com HTTP 400."""
    resposta = client.post(
        "/api/pdf/parse",
        files={"file": ("nota.txt", b"conteudo qualquer", "text/plain")},
    )
    assert resposta.status_code == 400


def test_medir_altura_html_sem_margem_fantasma_body() -> None:
    """
    Garante que o CSS com `html, body, p { margin: 0; padding: 0; }` elimina a margem
    padrão do User-Agent do MuPDF Story (uma linha de 11pt deve medir ~13pt, nunca ~36pt).
    """
    bloco = BlocoLayout(
        id="p1-b1",
        page=1,
        bbox=[72.0, 100.0, 500.0, 114.0],
        font_size=11.0,
        font_family="sans-serif",
        color="#111111",
        align="left",
        original_markdown="Linha simples de teste.",
    )
    altura = _medir_altura_html("<p>Linha simples de teste.</p>", _montar_css_bloco(bloco), 420.0, 11.0)
    assert 9.0 <= altura <= 20.0


def test_patching_inplace_preserva_paginas_e_altera_so_bloco_editado() -> None:
    """
    Valida que o Patching In-Place mantém o número de páginas e o conteúdo intocado
    na página 2 enquanto aplica a edição exata no bloco modificado da página 1.
    """
    doc = fitz.open()
    p1 = doc.new_page()
    p1.insert_text((72, 100), "Texto original da pagina um", fontsize=12)
    p2 = doc.new_page()
    p2.insert_text((72, 100), "Conteudo intocado da pagina dois", fontsize=12)
    pdf_original = doc.tobytes()
    doc.close()

    parsed = processar_pdf(pdf_original, "teste.pdf")
    assert parsed.page_count == 2
    assert len(parsed.blocks) >= 2

    markdown_editado = parsed.markdown.replace(
        "Texto original da pagina um", "Texto atualizado com fidelidade"
    )
    pdf_editado = aplicar_patch_pdf_original(
        ExportPdfRequest(
            filename="teste-editado.pdf",
            markdown=markdown_editado,
            original_pdf_base64=base64.b64encode(pdf_original).decode("ascii"),
            blocks=parsed.blocks,
        )
    )

    doc_final = fitz.open(stream=pdf_editado, filetype="pdf")
    assert len(doc_final) == 2
    texto_p1 = unicodedata.normalize("NFKC", doc_final[0].get_text("text"))
    texto_p2 = unicodedata.normalize("NFKC", doc_final[1].get_text("text"))
    assert "Texto atualizado com fidelidade" in texto_p1
    assert "Conteudo intocado da pagina dois" in texto_p2
    doc_final.close()


def test_reflow_dinamico_empurra_bloco_subsequente_sem_truncar() -> None:
    """
    Valida que, ao expandir um parágrafo além da caixa original, todo o novo texto é
    preservado sem truncamento e o bloco subsequente é deslocado para baixo sem sobreposição.
    """
    doc = fitz.open()
    p1 = doc.new_page()
    p1.insert_text((72, 90), "Primeiro paragrafo curto", fontsize=12)
    p1.insert_text((72, 130), "Segundo bloco que deve descer", fontsize=12)
    pdf_original = doc.tobytes()
    doc.close()

    parsed = processar_pdf(pdf_original, "reflow.pdf")
    assert len(parsed.blocks) >= 2
    y0_segundo_original = parsed.blocks[1].bbox[1]

    paragrafo_expandido = "\n".join(
        f"Linha expandida numero {i} com conteudo adicional para forcar reflow vertical."
        for i in range(1, 9)
    )
    markdown_editado = parsed.markdown.replace("Primeiro paragrafo curto", paragrafo_expandido)

    pdf_editado = aplicar_patch_pdf_original(
        ExportPdfRequest(
            filename="reflow-editado.pdf",
            markdown=markdown_editado,
            original_pdf_base64=base64.b64encode(pdf_original).decode("ascii"),
            blocks=parsed.blocks,
        )
    )

    doc_final = fitz.open(stream=pdf_editado, filetype="pdf")
    texto_completo = unicodedata.normalize(
        "NFKC", "\n".join(pag.get_text("text") for pag in doc_final)
    )
    assert "Linha expandida numero 1" in texto_completo
    assert "Linha expandida numero 8" in texto_completo
    assert "Segundo bloco que deve descer" in texto_completo

    ocorrencias = doc_final[0].search_for("Segundo bloco que deve descer")
    assert ocorrencias, "Segundo bloco deveria permanecer visível após o reflow."
    assert ocorrencias[0].y0 > y0_segundo_original + 40.0
    doc_final.close()


def test_reflow_absorve_folga_sem_mover_secao_distante() -> None:
    """
    Garante que um pequeno crescimento (ex: 1 para 2 linhas) empurra apenas o bloco
    imediatamente colidido e preserva intocadas as seções distantes abaixo.
    """
    doc = fitz.open()
    p1 = doc.new_page()
    p1.insert_text((72, 90), "Linha curta inicial.", fontsize=11)
    p1.insert_text((72, 112), "Paragrafo logo abaixo.", fontsize=11)
    p1.insert_text((72, 220), "Secao distante que nao deve se mover.", fontsize=12)
    pdf_original = doc.tobytes()
    doc.close()

    parsed = processar_pdf(pdf_original, "folga.pdf")
    ocorrencia_orig = fitz.open(stream=pdf_original, filetype="pdf")[0].search_for(
        "Secao distante que nao deve se mover."
    )[0]

    frase_2_linhas = (
        "Esta linha era curta mas agora tem duas linhas completas para testar a absorcao "
        "de espaco em branco sem empurrar secoes distantes."
    )
    markdown_editado = parsed.markdown.replace("Linha curta inicial.", frase_2_linhas)

    pdf_editado = aplicar_patch_pdf_original(
        ExportPdfRequest(
            filename="folga-editado.pdf",
            markdown=markdown_editado,
            original_pdf_base64=base64.b64encode(pdf_original).decode("ascii"),
            blocks=parsed.blocks,
        )
    )

    doc_final = fitz.open(stream=pdf_editado, filetype="pdf")
    assert len(doc_final) == 1
    ocorrencia_nova = doc_final[0].search_for("Secao distante que nao deve se mover.")[0]
    assert abs(ocorrencia_nova.y0 - ocorrencia_orig.y0) < 1.0
    doc_final.close()


def test_linha_divisoria_horizontal_acompanha_titulo_deslocado() -> None:
    """
    Valida que uma linha divisória horizontal desenhada logo abaixo de um título é
    apagada na posição antiga e redesenhada acompanhando o título quando ele desce no reflow.
    """
    doc = fitz.open()
    p1 = doc.new_page()
    p1.insert_text((72, 90), "Paragrafo acima do titulo", fontsize=11)
    p1.insert_text((72, 135), "Secao com linha divisoria", fontsize=14)
    p1.draw_line(fitz.Point(72, 143), fitz.Point(520, 143), color=(0.1, 0.2, 0.4), width=1.2)
    p1.insert_text((72, 170), "Texto abaixo da divisoria", fontsize=11)
    pdf_original = doc.tobytes()
    doc.close()

    parsed = processar_pdf(pdf_original, "divisoria.pdf")
    paragrafo_longo = "\n".join(f"Linha adicional {i} empurrando o titulo e a divisoria." for i in range(1, 6))
    markdown_editado = parsed.markdown.replace("Paragrafo acima do titulo", paragrafo_longo)

    pdf_editado = aplicar_patch_pdf_original(
        ExportPdfRequest(
            filename="divisoria-editado.pdf",
            markdown=markdown_editado,
            original_pdf_base64=base64.b64encode(pdf_original).decode("ascii"),
            blocks=parsed.blocks,
        )
    )

    doc_final = fitz.open(stream=pdf_editado, filetype="pdf")
    pos_titulo = doc_final[0].search_for("Secao com linha divisoria")[0]
    linhas_finais = _extrair_linhas_divisorias_horizontais(doc_final[0])
    assert linhas_finais, "A linha divisoria deveria ser redesenhada abaixo do titulo."
    # A linha não deve mais ficar presa em y=143 e deve acompanhar o novo y1 do título
    assert all(linha.y0 > 155.0 for linha in linhas_finais)
    assert any(linha.y0 >= pos_titulo.y1 - 2.0 for linha in linhas_finais)
    doc_final.close()


def test_lista_numerada_isolada_preserva_numero_dois() -> None:
    """
    Garante que editar um bloco de item numerado isolado (`2. ...`) preserva o número `2.`
    em vez de reiniciar para `1.` no `insert_htmlbox`.
    """
    doc = fitz.open()
    p1 = doc.new_page()
    p1.insert_text((72, 90), "1. Primeiro item numerado.", fontsize=11)
    p1.insert_text((72, 115), "2. Segundo item numerado.", fontsize=11)
    pdf_original = doc.tobytes()
    doc.close()

    parsed = processar_pdf(pdf_original, "lista.pdf")
    markdown_editado = parsed.markdown.replace(
        "2. Segundo item numerado.", "2. Segundo item revisado com sucesso."
    )

    pdf_editado = aplicar_patch_pdf_original(
        ExportPdfRequest(
            filename="lista-editado.pdf",
            markdown=markdown_editado,
            original_pdf_base64=base64.b64encode(pdf_original).decode("ascii"),
            blocks=parsed.blocks,
        )
    )

    doc_final = fitz.open(stream=pdf_editado, filetype="pdf")
    texto = unicodedata.normalize("NFKC", doc_final[0].get_text("text"))
    assert "2. Segundo item revisado com sucesso." in texto
    doc_final.close()


def test_paginacao_automatica_cria_continuacao_quando_estoura_pagina() -> None:
    """
    Valida que, quando o conteúdo expandido ultrapassa o limite inferior da página,
    o motor cria automaticamente página(s) de continuação sem perder nenhum texto.
    """
    doc = fitz.open()
    p1 = doc.new_page()
    p1.insert_text((72, 100), "Bloco inicial da pagina unica", fontsize=12)
    p1.insert_text((72, 150), "Conclusao final preservada", fontsize=12)
    pdf_original = doc.tobytes()
    doc.close()

    parsed = processar_pdf(pdf_original, "paginacao.pdf")
    texto_gigante = "\n\n".join(
        f"Paragrafo extenso {i}: este texto serve para preencher toda a altura util da pagina e acionar a paginacao automatica."
        for i in range(1, 35)
    )
    markdown_editado = parsed.markdown.replace("Bloco inicial da pagina unica", texto_gigante)

    pdf_editado = aplicar_patch_pdf_original(
        ExportPdfRequest(
            filename="paginacao-editado.pdf",
            markdown=markdown_editado,
            original_pdf_base64=base64.b64encode(pdf_original).decode("ascii"),
            blocks=parsed.blocks,
        )
    )

    doc_final = fitz.open(stream=pdf_editado, filetype="pdf")
    assert len(doc_final) >= 2
    texto_total = unicodedata.normalize(
        "NFKC", "\n".join(pag.get_text("text") for pag in doc_final)
    )
    assert "Paragrafo extenso 1:" in texto_total
    assert "Paragrafo extenso 34:" in texto_total
    assert "Conclusao final preservada" in texto_total
    doc_final.close()


def test_endpoint_export_aceita_nome_unicode_e_retorna_pdf() -> None:
    """
    Valida ponta a ponta o endpoint POST /api/pdf/export inclusive com caracteres
    Unicode fora do Latin-1 (como travessão `—`) no nome do arquivo.
    """
    doc = fitz.open()
    p1 = doc.new_page()
    p1.insert_text((72, 100), "Relatorio original", fontsize=12)
    pdf_original = doc.tobytes()
    doc.close()

    parsed = processar_pdf(pdf_original, "Relatório — Versão Final.pdf")
    markdown_editado = parsed.markdown.replace("Relatorio original", "Relatorio revisado")

    resposta = client.post(
        "/api/pdf/export",
        json={
            "filename": "Relatório — Versão Final-editado.pdf",
            "markdown": markdown_editado,
            "original_pdf_base64": base64.b64encode(pdf_original).decode("ascii"),
            "blocks": [b.model_dump() for b in parsed.blocks],
        },
    )
    assert resposta.status_code == 200
    assert resposta.headers["content-type"] == "application/pdf"
    assert resposta.content.startswith(b"%PDF")


def test_export_com_cache_de_sessao_e_modo_preview() -> None:
    """
    Valida que, após a primeira requisição popular o cache de sessão com `pdf_cache_key`,
    as edições seguintes em modo `preview=True` funcionam sem reenviar `original_pdf_base64`.
    """
    doc = fitz.open()
    p1 = doc.new_page()
    p1.insert_text((72, 100), "Versao um do contrato", fontsize=12)
    pdf_original = doc.tobytes()
    doc.close()

    parsed = processar_pdf(pdf_original, "contrato.pdf")
    chave_cache = "sha256-teste-cache-sessao-01"
    blocos_dump = [b.model_dump() for b in parsed.blocks]

    resp_inicial = client.post(
        "/api/pdf/export",
        json={
            "filename": "contrato-editado.pdf",
            "markdown": parsed.markdown.replace("Versao um do contrato", "Versao dois"),
            "original_pdf_base64": base64.b64encode(pdf_original).decode("ascii"),
            "pdf_cache_key": chave_cache,
            "preview": True,
            "blocks": blocos_dump,
        },
    )
    assert resp_inicial.status_code == 200

    resp_cache = client.post(
        "/api/pdf/export",
        json={
            "filename": "contrato-editado.pdf",
            "markdown": parsed.markdown.replace("Versao um do contrato", "Versao tres em cache"),
            "pdf_cache_key": chave_cache,
            "preview": True,
            "blocks": blocos_dump,
        },
    )
    assert resp_cache.status_code == 200
    doc_final = fitz.open(stream=resp_cache.content, filetype="pdf")
    texto_final = unicodedata.normalize("NFKC", doc_final[0].get_text("text"))
    assert "Versao tres em cache" in texto_final
    doc_final.close()


def test_export_cache_miss_retorna_410() -> None:
    """
    Garante que uma chave ausente no cache de sessão retorne HTTP 410 (`PDF_CACHE_MISS`)
    para que o front-end reenvie o Base64 de forma transparente.
    """
    resposta = client.post(
        "/api/pdf/export",
        json={
            "filename": "inexistente.pdf",
            "markdown": "<!-- block:p1-b1 -->\nTexto",
            "pdf_cache_key": "chave-inexistente-no-servidor",
            "preview": True,
            "blocks": [
                {
                    "id": "p1-b1",
                    "page": 1,
                    "bbox": [72.0, 90.0, 300.0, 110.0],
                    "font_size": 12.0,
                    "font_family": "sans-serif",
                    "color": "#111111",
                    "align": "left",
                    "original_markdown": "Texto",
                }
            ],
        },
    )
    assert resposta.status_code == 410
    assert resposta.json()["detail"] == "PDF_CACHE_MISS"


def test_marcador_vetorial_acompanha_item_lista_deslocado() -> None:
    """
    Garante que marcadores de lista vetoriais (círculos desenhados à esquerda do item)
    sejam apagados na posição antiga e redesenhados acompanhando o item quando o reflow
    empurra o bloco para baixo.
    """
    doc = fitz.open()
    p1 = doc.new_page()
    p1.insert_text((72, 100), "Item superior curto.", fontsize=11)
    # Desenha um círculo vetorial típico de <ul><li> à esquerda do texto em y=130
    p1.draw_circle(fitz.Point(78, 126), 2.0, color=(0.1, 0.1, 0.1), fill=(0.1, 0.1, 0.1))
    p1.insert_text((90, 130), "Marcador vetorial que deve descer.", fontsize=11)
    pdf_original = doc.tobytes()
    doc.close()

    parsed = processar_pdf(pdf_original, "marcador-vetorial.pdf")
    expansao = "\n".join(
        f"Linha adicional {i} empurrando o item com marcador vetorial para baixo."
        for i in range(1, 6)
    )
    markdown_editado = parsed.markdown.replace("Item superior curto.", expansao)

    pdf_editado = aplicar_patch_pdf_original(
        ExportPdfRequest(
            filename="marcador-vetorial-editado.pdf",
            markdown=markdown_editado,
            original_pdf_base64=base64.b64encode(pdf_original).decode("ascii"),
            blocks=parsed.blocks,
        )
    )

    doc_final = fitz.open(stream=pdf_editado, filetype="pdf")
    pos_item = doc_final[0].search_for("Marcador vetorial que deve descer.")[0]
    assert pos_item.y0 > 140.0, "O bloco com marcador deveria ter descido apos a expansao."
    marcadores_finais = _extrair_marcadores_vetoriais(doc_final[0])
    assert marcadores_finais, "O marcador vetorial deveria ser redesenhado ao lado do item."
    assert all(m.y0 > 140.0 for m in marcadores_finais)
    assert any(pos_item.y0 - 4.0 <= (m.y0 + m.y1) / 2.0 <= pos_item.y1 + 4.0 for m in marcadores_finais)
    doc_final.close()


def test_eh_continuacao_paragrafo_evita_partir_linhas_adjacentes() -> None:
    """
    Valida que duas linhas adjacentes do mesmo parágrafo são reconhecidas como unidade
    contínua, enquanto títulos, listas ou blocos distantes permanecem independentes.
    """
    linha1 = BlocoLayout(
        id="p1-b1",
        page=1,
        bbox=[72.0, 500.0, 520.0, 514.0],
        font_size=11.0,
        font_family="sans-serif",
        color="#111111",
        align="left",
        original_markdown="Primeira linha do paragrafo acima da figura.",
    )
    linha2 = BlocoLayout(
        id="p1-b2",
        page=1,
        bbox=[72.0, 517.0, 260.0, 531.0],
        font_size=11.0,
        font_family="sans-serif",
        color="#111111",
        align="left",
        original_markdown="diagrama permanece intacto.",
    )
    titulo = BlocoLayout(
        id="p1-b3",
        page=1,
        bbox=[72.0, 518.0, 320.0, 534.0],
        font_size=14.0,
        font_family="sans-serif",
        color="#111111",
        align="left",
        original_markdown="## Proxima Secao",
    )

    assert _eh_continuacao_paragrafo(linha1, linha2, linha1.original_markdown, linha2.original_markdown) is True
    assert _eh_continuacao_paragrafo(linha1, titulo, linha1.original_markdown, titulo.original_markdown) is False
