from fastapi.testclient import TestClient
from app.main import app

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
