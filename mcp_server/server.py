"""
Servidor MCP (Model Context Protocol) do MarkPDF (RF-03).

Permite que agentes de IA leiam e editem PDFs de forma cirúrgica e econômica em tokens,
encapsulando os endpoints `/api/pdf/*` e `/api/sections/*` do back-end do MarkPDF:
- `pdf_open_session(file_path)`
- `pdf_get_outline(pdf_id)`
- `pdf_read_section(pdf_id, section_id)`
- `pdf_patch_section(pdf_id, section_id, new_markdown, expected_hash)`
- `pdf_export(pdf_id, output_path)`
- `pdf_close_session(pdf_id)`
"""
from __future__ import annotations

import base64
from dataclasses import dataclass, field
import hashlib
import os
from pathlib import Path
import time
from typing import Any
import uuid
import httpx

# URL base da API do MarkPDF (pode ser apontada para localhost ou Render)
DEFAULT_API_URL = os.getenv("MARKPDF_API_URL", "http://localhost:8000").rstrip("/")
TTL_SESSAO_SEGUNDOS = 30 * 60  # 30 minutos (RN-03.5)


@dataclass
class SessaoPdfMcp:
    """Mantém o estado mínimo de um PDF aberto em memória durante a sessão do agente."""
    pdf_id: str
    filename: str
    pdf_cache_key: str
    original_pdf_base64: str
    markdown: str
    blocks: list[dict[str, Any]] = field(default_factory=list)
    criado_em: float = field(default_factory=time.monotonic)


class ClienteMarkPdfMcp:
    """
    Camada de serviço reutilizável tanto pelo servidor MCP (`FastMCP`) quanto por testes
    automatizados com `httpx.Client` (inclusive `TestClient`/ASGI in-process).
    """

    def __init__(
        self,
        api_url: str = DEFAULT_API_URL,
        http_client: httpx.Client | None = None,
    ) -> None:
        self.api_url = api_url.rstrip("/")
        self._client = http_client or httpx.Client(base_url=self.api_url, timeout=60.0)
        self._sessoes: dict[str, SessaoPdfMcp] = {}

    def _limpar_sessoes_expiradas(self) -> None:
        agora = time.monotonic()
        expiradas = [
            pid
            for pid, sessao in self._sessoes.items()
            if (agora - sessao.criado_em) > TTL_SESSAO_SEGUNDOS
        ]
        for pid in expiradas:
            self._sessoes.pop(pid, None)

    def _obter_sessao(self, pdf_id: str) -> SessaoPdfMcp:
        self._limpar_sessoes_expiradas()
        sessao = self._sessoes.get(pdf_id)
        if sessao is None:
            raise KeyError(f"Sessão '{pdf_id}' não encontrada ou expirada.")
        return sessao

    def pdf_open_session(self, file_path: str) -> dict[str, Any]:
        """Carrega um arquivo PDF local via `/api/pdf/parse` e cria uma sessão isolada."""
        caminho = Path(file_path)
        if not caminho.exists() or not caminho.is_file():
            raise FileNotFoundError(f"Arquivo PDF não encontrado: {file_path}")

        pdf_bytes = caminho.read_bytes()
        chave_cache = hashlib.sha256(pdf_bytes).hexdigest()

        resp = self._client.post(
            "/api/pdf/parse",
            files={"file": (caminho.name, pdf_bytes, "application/pdf")},
            data={"ocr_mode": "auto", "ocr_lang": "por+eng"},
        )
        resp.raise_for_status()
        dados = resp.json()

        pdf_id = f"pdf-{uuid.uuid4().hex[:10]}"
        self._sessoes[pdf_id] = SessaoPdfMcp(
            pdf_id=pdf_id,
            filename=dados["filename"],
            pdf_cache_key=chave_cache,
            original_pdf_base64=base64.b64encode(pdf_bytes).decode("ascii"),
            markdown=dados["markdown"],
            blocks=dados.get("blocks", []),
        )
        return {
            "pdf_id": pdf_id,
            "filename": dados["filename"],
            "page_count": dados["page_count"],
            "extraction_mode": dados["extraction_mode"],
            "sections_count": len(dados.get("sections", [])),
        }

    def pdf_get_outline(self, pdf_id: str) -> list[dict[str, Any]]:
        """Retorna somente o índice estruturado de seções com prévia <= 120 chars (RN-03.1)."""
        sessao = self._obter_sessao(pdf_id)
        resp = self._client.post(
            "/api/sections/outline",
            json={"markdown": sessao.markdown},
        )
        resp.raise_for_status()
        return resp.json()

    def pdf_read_section(self, pdf_id: str, section_id: str) -> dict[str, Any]:
        """Lê exclusivamente o Markdown da seção solicitada + seu `content_hash`."""
        sessao = self._obter_sessao(pdf_id)
        resp = self._client.post(
            "/api/sections/read",
            json={"markdown": sessao.markdown, "section_id": section_id},
        )
        if resp.status_code == 404:
            return {"error": "section_not_found", "detail": resp.json().get("detail")}
        resp.raise_for_status()
        return resp.json()

    def pdf_patch_section(
        self,
        pdf_id: str,
        section_id: str,
        new_markdown: str,
        expected_hash: str | None = None,
    ) -> dict[str, Any]:
        """
        Aplica patch cirúrgico na seção alvo com controle opcional de concorrência (`expected_hash`).
        """
        sessao = self._obter_sessao(pdf_id)
        resp = self._client.post(
            "/api/sections/patch",
            json={
                "markdown": sessao.markdown,
                "section_id": section_id,
                "new_content": new_markdown,
                "expected_hash": expected_hash,
            },
        )
        if resp.status_code in (404, 409):
            return {
                "error": "conflict" if resp.status_code == 409 else "section_not_found",
                "status_code": resp.status_code,
                "detail": resp.json().get("detail"),
            }
        resp.raise_for_status()
        dados = resp.json()
        sessao.markdown = dados["markdown"]
        return {
            "status": "patched",
            "pdf_id": pdf_id,
            "section_id": section_id,
            "new_hash": dados.get("new_hash", ""),
        }

    def pdf_export(self, pdf_id: str, output_path: str) -> dict[str, Any]:
        """
        Exporta o PDF final preservando diagramação via Patching In-Place + Reflow (RN-03.4)
        e grava o arquivo no `output_path` indicado.
        """
        sessao = self._obter_sessao(pdf_id)
        resp = self._client.post(
            "/api/pdf/export",
            json={
                "filename": Path(output_path).name or sessao.filename,
                "markdown": sessao.markdown,
                "original_pdf_base64": sessao.original_pdf_base64,
                "pdf_cache_key": sessao.pdf_cache_key,
                "preview": False,
                "blocks": sessao.blocks,
            },
        )
        resp.raise_for_status()
        destino = Path(output_path)
        destino.parent.mkdir(parents=True, exist_ok=True)
        destino.write_bytes(resp.content)
        return {
            "status": "exported",
            "output_path": str(destino.resolve()),
            "bytes": len(resp.content),
        }

    def pdf_close_session(self, pdf_id: str) -> dict[str, Any]:
        """Encerra a sessão local e solicita descarte imediato do cache no servidor (RN-03.5)."""
        sessao = self._sessoes.pop(pdf_id, None)
        if sessao is None:
            return {"status": "not_found", "pdf_id": pdf_id}

        try:
            self._client.delete(f"/api/pdf/cache/{sessao.pdf_cache_key}")
        except Exception:
            pass
        return {"status": "closed", "pdf_id": pdf_id}


def criar_servidor_mcp(api_url: str = DEFAULT_API_URL):
    """Instancia o servidor oficial `FastMCP` registrando todas as ferramentas do MarkPDF."""
    from mcp.server.fastmcp import FastMCP

    mcp = FastMCP("markpdf-mcp-server")
    cliente = ClienteMarkPdfMcp(api_url=api_url)

    @mcp.tool()
    def pdf_open_session(file_path: str) -> dict[str, Any]:
        """Abre um PDF local no MarkPDF e retorna `pdf_id` e resumo de seções."""
        return cliente.pdf_open_session(file_path)

    @mcp.tool()
    def pdf_get_outline(pdf_id: str) -> list[dict[str, Any]]:
        """Retorna somente o índice hierárquico das seções (economia de tokens)."""
        return cliente.pdf_get_outline(pdf_id)

    @mcp.tool()
    def pdf_read_section(pdf_id: str, section_id: str) -> dict[str, Any]:
        """Lê apenas o conteúdo Markdown e o `content_hash` de uma seção específica."""
        return cliente.pdf_read_section(pdf_id, section_id)

    @mcp.tool()
    def pdf_patch_section(
        pdf_id: str,
        section_id: str,
        new_markdown: str,
        expected_hash: str | None = None,
    ) -> dict[str, Any]:
        """Aplica alteração cirúrgica em uma seção validando `expected_hash`."""
        return cliente.pdf_patch_section(pdf_id, section_id, new_markdown, expected_hash)

    @mcp.tool()
    def pdf_export(pdf_id: str, output_path: str) -> dict[str, Any]:
        """Gera e salva o PDF final preservando a diagramação original."""
        return cliente.pdf_export(pdf_id, output_path)

    @mcp.tool()
    def pdf_close_session(pdf_id: str) -> dict[str, Any]:
        """Fecha a sessão e descarta imediatamente o PDF da memória do servidor."""
        return cliente.pdf_close_session(pdf_id)

    return mcp


if __name__ == "__main__":
    servidor = criar_servidor_mcp()
    servidor.run()
