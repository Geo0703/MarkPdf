# MarkPDF MCP Server (RF-03)

Servidor **Model Context Protocol (MCP)** para edição cirúrgica de PDFs via agentes de IA com economia de tokens (>= 70% em documentos multipágina).

## Instalação

```bash
pip install -r mcp_server/requirements.txt
```

## Execução

Defina `MARKPDF_API_URL` apontando para a instância do back-end do MarkPDF (padrão: `http://localhost:8000` ou `https://markpdf-api.onrender.com`):

```bash
MARKPDF_API_URL=https://markpdf-api.onrender.com python -m mcp_server.server
```

## Ferramentas Expostas

- `pdf_open_session(file_path)` — envia o PDF para parsing e cria uma sessão isolada (`TTL 30 min`).
- `pdf_get_outline(pdf_id)` — retorna apenas o índice de seções com prévia limitada a 120 caracteres e `content_hash`.
- `pdf_read_section(pdf_id, section_id)` — lê exclusivamente o Markdown da seção alvo.
- `pdf_patch_section(pdf_id, section_id, new_markdown, expected_hash)` — aplica patch determinístico com proteção contra conflito (`HTTP 409`).
- `pdf_export(pdf_id, output_path)` — gera o PDF final preservando a diagramação original via Patching In-Place + Reflow.
- `pdf_close_session(pdf_id)` — encerra a sessão e aciona `DELETE /api/pdf/cache/{key}` para descarte imediato na RAM do servidor.
