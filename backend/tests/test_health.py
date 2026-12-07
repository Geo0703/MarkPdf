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
    # Normaliza NFKC para decompor eventuais ligaduras tipográficas (ex: ﬁ -> fi)
    texto_p1 = unicodedata.normalize("NFKC", doc_final[0].get_text("text"))
    texto_p2 = unicodedata.normalize("NFKC", doc_final[1].get_text("text"))
    assert "Texto atualizado com fidelidade" in texto_p1
    assert "Conteudo intocado da pagina dois" in texto_p2
    doc_final.close()
