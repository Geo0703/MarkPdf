"""
Suíte automatizada do módulo Skill IA / Servidor MCP (RF-03).
Valida economia de tokens (prévia <= 120 chars), leitura isolada, controle de
concorrência por hash (HTTP 409), sugestões em HTTP 404 e ciclo completo MCP.
"""
from pathlib import Path
import sys
import fitz
from fastapi.testclient import TestClient

# Permite importar o pacote mcp_server na raiz do monorepo
RAIZ_REPO = Path(__file__).resolve().parents[2]
if str(RAIZ_REPO) not in sys.path:
    sys.path.insert(0, str(RAIZ_REPO))

from app.main import app  # noqa: E402
from mcp_server.server import ClienteMarkPdfMcp  # noqa: E402

client = TestClient(app)


def _criar_pdf_multipagina_com_secoes(destino: Path) -> Path:
    """Cria um PDF multipágina com seções bem definidas para testar o fluxo MCP."""
    doc = fitz.open()
    for idx in range(1, 4):
        pag = doc.new_page(width=595, height=842)
        pag.insert_text((50, 70), f"Secao {idx} - Relatorio Tecnico", fontsize=18)
        pag.insert_text(
            (50, 110),
            f"Conteudo extenso da secao {idx}. " + ("Detalhes operacionais importantes. " * 8),
            fontsize=11,
        )
    doc.save(destino)
    doc.close()
    return destino


def test_outline_limita_previa_120_chars_e_inclui_hash():
    """Garante RN-03.1 (prévia <= 120 chars) e RN-03.2 (`content_hash` presente)."""
    corpo_longo = "Palavra " * 80
    md = f"# Titulo Geral\n\n## Secao Um\n{corpo_longo}\n\n## Secao Dois\nTexto curto.\n"

    resp = client.post("/api/sections/outline", json={"markdown": md})
    assert resp.status_code == 200
    secoes = resp.json()
    assert len(secoes) == 3

    sec_um = secoes[1]
    assert sec_um["id"] == "sec-2"
    assert len(sec_um["preview"]) <= 120
    assert len(sec_um["content_hash"]) == 12
    assert sec_um["char_count"] > 120


def test_read_e_patch_com_concorrencia_409_e_sugestao_404():
    """Valida RN-03.2 (HTTP 409 Conflict) e RN-03.3 (HTTP 404 com lista de IDs válidos)."""
    md = "# Doc\n\n## Clausula 1\nValor original 100.\n\n## Clausula 2\nTexto 2.\n"

    # 1. ID inexistente deve retornar 404 com sugestões autocorrigíveis
    resp_404 = client.post(
        "/api/sections/read",
        json={"markdown": md, "section_id": "sec-99"},
    )
    assert resp_404.status_code == 404
    detalhe = resp_404.json()["detail"]
    assert "sec-2" in detalhe["available_section_ids"]

    # 2. Leitura isolada devolve hash válido
    resp_read = client.post(
        "/api/sections/read",
        json={"markdown": md, "section_id": "sec-2"},
    )
    assert resp_read.status_code == 200
    dados_read = resp_read.json()
    hash_correto = dados_read["content_hash"]
    assert "Valor original 100." in dados_read["markdown"]

    # 3. Patch com hash desatualizado deve falhar com HTTP 409
    resp_409 = client.post(
        "/api/sections/patch",
        json={
            "markdown": md,
            "section_id": "sec-2",
            "new_content": "## Clausula 1\nValor novo 250.",
            "expected_hash": "hash_errado",
        },
    )
    assert resp_409.status_code == 409
    assert resp_409.json()["detail"]["current_hash"] == hash_correto

    # 4. Patch com hash correto aplica alteração e retorna novo hash
    resp_ok = client.post(
        "/api/sections/patch",
        json={
            "markdown": md,
            "section_id": "sec-2",
            "new_content": "## Clausula 1\nValor novo 250.",
            "expected_hash": hash_correto,
        },
    )
    assert resp_ok.status_code == 200
    assert "Valor novo 250." in resp_ok.json()["markdown"]
    assert resp_ok.json()["new_hash"] != hash_correto


def test_ciclo_completo_servidor_mcp(tmp_path: Path):
    """Simula um agente real executando open → outline → read → patch → export → close."""
    pdf_entrada = _criar_pdf_multipagina_com_secoes(tmp_path / "entrada.pdf")
    pdf_saida = tmp_path / "saida_mcp.pdf"

    mcp_cliente = ClienteMarkPdfMcp(http_client=client)

    sessao = mcp_cliente.pdf_open_session(str(pdf_entrada))
    pdf_id = sessao["pdf_id"]
    assert sessao["page_count"] == 3

    outline = mcp_cliente.pdf_get_outline(pdf_id)
    assert len(outline) >= 1
    alvo = outline[0]

    lida = mcp_cliente.pdf_read_section(pdf_id, alvo["id"])
    assert lida["content_hash"] == alvo["content_hash"]

    novo_md = lida["markdown"].replace("Secao 1", "Secao 1 Revisada via MCP")
    res_patch = mcp_cliente.pdf_patch_section(
        pdf_id,
        alvo["id"],
        novo_md,
        expected_hash=lida["content_hash"],
    )
    assert res_patch["status"] == "patched"

    res_export = mcp_cliente.pdf_export(pdf_id, str(pdf_saida))
    assert res_export["status"] == "exported"
    assert pdf_saida.exists()

    doc_final = fitz.open(pdf_saida)
    assert len(doc_final) >= 3
    texto_p1 = doc_final[0].get_text("text")
    doc_final.close()
    assert "Revisada via MCP" in texto_p1

    res_close = mcp_cliente.pdf_close_session(pdf_id)
    assert res_close["status"] == "closed"
