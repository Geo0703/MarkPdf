import base64
import unicodedata
import fitz
from fastapi.testclient import TestClient
from app.main import app
from app.schemas.pdf_schemas import ExportPdfRequest
from app.services.pdf_builder import aplicar_patch_pdf_original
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
    # Normaliza NFKC para decompor eventuais ligaduras tipográficas (ex: fi -> fi)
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

    # Confirma que o segundo bloco foi empurrado para baixo em relação à posição original
    ocorrencias = doc_final[0].search_for("Segundo bloco que deve descer")
    assert ocorrencias, "Segundo bloco deveria permanecer visível após o reflow."
    assert ocorrencias[0].y0 > y0_segundo_original + 40.0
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
