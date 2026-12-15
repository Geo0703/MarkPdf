"""
Suíte automatizada das funcionalidades v2.0 do MarkPDF:
- RF-01: POST /api/pdf/to-markdown (JSON, .md direto e .zip com imagens, sem comentários internos)
- RF-02: POST /api/markdown/to-pdf (5 temas CSS, anti-SSRF, limite 2 MB)
- RF-05: POST /api/pdf/pages/transform (reordenar, girar, excluir, proteção última página, mesclar)
- RF-06: Tabelas GFM + Overlays PNG/JPEG em coordenadas percentuais
- RF-08: Tarja definitiva LGPD (`||...||`), criptografia AES-256 e DELETE /api/pdf/cache/{key}
"""
import base64
import hashlib
import io
import json
import zipfile
import fitz
from PIL import Image
import pytest
from fastapi.testclient import TestClient
from app.main import app
from app.services.markdown_pdf_service import url_fetcher_seguro
from app.services.pdf_cache import cache_pdf_sessao

client = TestClient(app)


def _gerar_pdf_simples(textos_por_pagina: list[str]) -> bytes:
    """Gera um PDF em memória com uma página por texto informado."""
    doc = fitz.open()
    for texto in textos_por_pagina:
        pag = doc.new_page(width=595, height=842)
        pag.insert_text((50, 80), texto, fontsize=14)
    dados = doc.tobytes()
    doc.close()
    return dados


def _gerar_png_base64() -> str:
    """Cria uma assinatura PNG transparente mínima em Base64."""
    img = Image.new("RGBA", (120, 40), (0, 0, 0, 0))
    for x in range(10, 110):
        img.putpixel((x, 20), (15, 23, 42, 255))
    buf = io.BytesIO()
    img.save(buf, format="PNG")
    return base64.b64encode(buf.getvalue()).decode("ascii")


# ---------------------------------------------------------------------------
# RF-01 — PDF → Markdown (.md e .zip)
# ---------------------------------------------------------------------------
def test_rf01_pdf_to_markdown_json_md_e_zip():
    """Valida retorno JSON com estatísticas, download .md limpo e pacote .zip com imagens."""
    doc = fitz.open()
    pag = doc.new_page(width=595, height=842)
    pag.insert_text((50, 70), "Relatorio Financeiro Anual", fontsize=18)
    pag.insert_text((50, 110), "Receita total consolidada de R$ 1.500.000,00.", fontsize=11)
    # Embute imagem para validar extração no .zip
    img_bytes = base64.b64decode(_gerar_png_base64())
    pag.insert_image(fitz.Rect(50, 150, 200, 210), stream=img_bytes)
    pdf_bytes = doc.tobytes()
    doc.close()

    # 1. Formato JSON
    resp_json = client.post(
        "/api/pdf/to-markdown",
        files={"file": ("relatorio.pdf", pdf_bytes, "application/pdf")},
        data={"include_images": "true", "response_format": "json"},
    )
    assert resp_json.status_code == 200
    dados = resp_json.json()
    assert dados["filename"] == "relatorio.md"
    assert "<!-- block:" not in dados["markdown"]
    assert dados["stats"]["words"] > 0
    assert dados["stats"]["estimated_tokens"] > 0
    assert len(dados["images"]) >= 1

    # 2. Formato ZIP
    resp_zip = client.post(
        "/api/pdf/to-markdown",
        files={"file": ("relatorio.pdf", pdf_bytes, "application/pdf")},
        data={"include_images": "true", "response_format": "zip"},
    )
    assert resp_zip.status_code == 200
    assert resp_zip.headers["content-type"] == "application/zip"
    with zipfile.ZipFile(io.BytesIO(resp_zip.content)) as zf:
        nomes = zf.namelist()
        assert "relatorio.md" in nomes
        assert any(n.startswith("images/") for n in nomes)


# ---------------------------------------------------------------------------
# RF-02 — Markdown → PDF com 5 temas + proteção SSRF + limite 2 MB
# ---------------------------------------------------------------------------
@pytest.mark.parametrize(
    "tema",
    ["corporativo", "academico", "curriculo", "tecnico", "minimalista"],
)
def test_rf02_markdown_para_pdf_todos_os_temas(tema: str):
    """Garante que os 5 temas CSS renderizam PDF válido via WeasyPrint."""
    md = (
        f"# Documento Tema {tema.title()}\n\n"
        "## 1. Resumo\n"
        "Parágrafo com **negrito**, `código inline` e checklist:\n\n"
        "- [x] Item concluído\n"
        "- [ ] Item pendente\n\n"
        "| Coluna A | Coluna B |\n"
        "| --- | --- |\n"
        "| Valor 1 | Valor 2 |\n"
    )
    resp = client.post(
        "/api/markdown/to-pdf",
        json={
            "filename": f"teste-{tema}.pdf",
            "markdown": md,
            "theme": tema,
            "page_size": "A4",
            "footer_page_numbers": True,
        },
    )
    assert resp.status_code == 200
    assert resp.headers["content-type"] == "application/pdf"
    doc = fitz.open(stream=resp.content, filetype="pdf")
    assert len(doc) >= 1
    assert f"Documento Tema {tema.title()}" in doc[0].get_text("text")
    doc.close()


def test_rf02_bloqueia_ssrf_e_limite_2mb():
    """Garante RN-02.1 (bloqueio SSRF) e RN-02.2 (payload > 2 MB retorna HTTP 413)."""
    with pytest.raises(ValueError):
        url_fetcher_seguro("http://127.0.0.1:8000/interno")
    with pytest.raises(ValueError):
        url_fetcher_seguro("http://169.254.169.254/latest/meta-data/")
    with pytest.raises(ValueError):
        url_fetcher_seguro("file:///etc/passwd")

    md_gigante = "A" * (2 * 1024 * 1024 + 100)
    resp = client.post(
        "/api/markdown/to-pdf",
        json={"filename": "grande.pdf", "markdown": md_gigante, "theme": "minimalista"},
    )
    assert resp.status_code == 413


# ---------------------------------------------------------------------------
# RF-05 — Gestão Essencial de Páginas
# ---------------------------------------------------------------------------
def test_rf05_reordenar_girar_excluir_e_mesclar_paginas():
    """Valida reordenação, rotação, proteção contra documento vazio e mesclagem."""
    pdf_base = _gerar_pdf_simples(["PAGINA_UM", "PAGINA_DOIS", "PAGINA_TRES"])
    pdf_extra = _gerar_pdf_simples(["PAGINA_MESCLADA"])

    # 1. Impede exclusão de todas as páginas (RN-05.1)
    resp_vazio = client.post(
        "/api/pdf/pages/transform",
        files={"file": ("base.pdf", pdf_base, "application/pdf")},
        data={"filename": "base.pdf", "order": json.dumps([])},
    )
    assert resp_vazio.status_code == 422

    # 2. Inverte para [3, 1] (exclui pág 2), gira pág 3 em 90° e mescla pdf_extra
    resp_ok = client.post(
        "/api/pdf/pages/transform",
        files=[
            ("file", ("base.pdf", pdf_base, "application/pdf")),
            ("merge_pdfs", ("extra.pdf", pdf_extra, "application/pdf")),
        ],
        data={
            "filename": "base.pdf",
            "order": json.dumps([3, 1]),
            "rotations": json.dumps({"3": 90}),
        },
    )
    assert resp_ok.status_code == 200
    dados = resp_ok.json()
    assert dados["page_count"] == 3

    doc_res = fitz.open(stream=base64.b64decode(dados["pdf_base64"]), filetype="pdf")
    assert "PAGINA_TRES" in doc_res[0].get_text("text")
    assert doc_res[0].rotation == 90
    assert "PAGINA_UM" in doc_res[1].get_text("text")
    assert "PAGINA_MESCLADA" in doc_res[2].get_text("text")
    doc_res.close()


# ---------------------------------------------------------------------------
# RF-06 — Overlays (Assinatura/Imagem PNG) + Tabelas GFM
# ---------------------------------------------------------------------------
def test_rf06_insercao_overlay_assinatura_em_coordenadas_percentuais():
    """Valida que um overlay PNG é embutido na página indicada usando coordenadas %."""
    pdf_base = _gerar_pdf_simples(["Contrato para assinatura"])
    parsed = client.post(
        "/api/pdf/parse",
        files={"file": ("contrato.pdf", pdf_base, "application/pdf")},
    ).json()

    resp = client.post(
        "/api/pdf/export",
        json={
            "filename": "contrato-assinado.pdf",
            "markdown": parsed["markdown"],
            "original_pdf_base64": base64.b64encode(pdf_base).decode("ascii"),
            "blocks": parsed["blocks"],
            "preview": False,
            "overlays": [
                {
                    "id": "sig-1",
                    "page": 1,
                    "type": "signature",
                    "x_pct": 10.0,
                    "y_pct": 70.0,
                    "width_pct": 30.0,
                    "height_pct": 10.0,
                    "data_base64": _gerar_png_base64(),
                    "mime_type": "image/png",
                }
            ],
        },
    )
    assert resp.status_code == 200
    doc = fitz.open(stream=resp.content, filetype="pdf")
    assert len(doc[0].get_images(full=True)) >= 1
    doc.close()


# ---------------------------------------------------------------------------
# RF-08 — Tarja Definitiva LGPD + Senha AES-256 + DELETE /api/pdf/cache/{key}
# ---------------------------------------------------------------------------
def test_rf08_tarja_lgpd_remove_texto_da_camada_pdf():
    """Garante RN-08.1: texto entre `||...||` NÃO existe mais em `page.get_text()`."""
    segredo = "CPF 123.456.789-00"
    pdf_base = _gerar_pdf_simples([f"Cliente Joao Silva - {segredo} - Ativo"])
    parsed = client.post(
        "/api/pdf/parse",
        files={"file": ("lgpd.pdf", pdf_base, "application/pdf")},
    ).json()

    md_tarjado = parsed["markdown"].replace(segredo, f"||{segredo}||")
    resp = client.post(
        "/api/pdf/export",
        json={
            "filename": "lgpd-tarjado.pdf",
            "markdown": md_tarjado,
            "original_pdf_base64": base64.b64encode(pdf_base).decode("ascii"),
            "blocks": parsed["blocks"],
            "preview": False,
        },
    )
    assert resp.status_code == 200
    doc = fitz.open(stream=resp.content, filetype="pdf")
    texto_extraido = doc[0].get_text("text")
    doc.close()

    assert "123.456.789-00" not in texto_extraido
    assert "Cliente Joao Silva" in texto_extraido


def test_rf08_exportacao_com_senha_aes256_e_descarte_cache():
    """Valida RN-08.2/08.3 (AES-256 somente em preview=False) e RN-08.5 (DELETE 204)."""
    pdf_base = _gerar_pdf_simples(["Documento Confidencial"])
    chave = hashlib.sha256(pdf_base).hexdigest()
    parsed = client.post(
        "/api/pdf/parse",
        files={"file": ("conf.pdf", pdf_base, "application/pdf")},
    ).json()

    resp = client.post(
        "/api/pdf/export",
        json={
            "filename": "conf-protegido.pdf",
            "markdown": parsed["markdown"],
            "original_pdf_base64": base64.b64encode(pdf_base).decode("ascii"),
            "pdf_cache_key": chave,
            "blocks": parsed["blocks"],
            "preview": False,
            "security": {
                "user_password": "segredo2026",
                "allow_print": True,
                "allow_copy": False,
            },
        },
    )
    assert resp.status_code == 200

    doc = fitz.open(stream=resp.content, filetype="pdf")
    assert bool(doc.needs_pass) is True
    assert doc.authenticate("errada") == 0
    assert doc.authenticate("segredo2026") > 0
    assert "Documento Confidencial" in doc[0].get_text("text")
    doc.close()

    # Confirma que a chave está em cache e é removida via DELETE retornando 204
    assert cache_pdf_sessao.obter(chave) is not None
    resp_del = client.delete(f"/api/pdf/cache/{chave}")
    assert resp_del.status_code == 204
    assert cache_pdf_sessao.obter(chave) is None
