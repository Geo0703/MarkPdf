---
name: markpdf-section-editor
description: Edita seções específicas de documentos PDF gerenciados pelo MarkPDF via API ou Servidor MCP, economizando >= 70% de tokens ao ler apenas o índice e aplicar patches pontuais com controle de concorrência.
---

# MarkPDF — Skill de Edição Econômica em Tokens (v2.0)

## Objetivo
Permitir que um agente de IA consulte, audite e edite documentos PDF no **MarkPDF** sem carregar o arquivo binário nem o Markdown completo em cada interação, preservando 100% da diagramação original via motor *Patching In-Place + Reflow*.

## Fluxo Obrigatório (Economia de Tokens)

1. **Abrir sessão (`pdf_open_session` ou `POST /api/pdf/parse`):**
   Carregue o PDF uma única vez para receber `pdf_id`, `blocks` e o documento indexado.
2. **Obter apenas o índice (`pdf_get_outline` / `POST /api/sections/outline`):**
   Retorna somente `{ id, title, level, startLine, endLine, preview (<= 120 chars), char_count, content_hash, page }`.
   Nunca carregue o corpo inteiro do documento antes de consultar o índice.
3. **Ler exclusivamente a seção alvo (`pdf_read_section` / `POST /api/sections/read`):**
   Envie `{ "markdown": "...", "section_id": "sec-2" }` para obter apenas o trecho necessário e seu `content_hash`.
4. **Aplicar patch determinístico com controle de versão (`pdf_patch_section` / `POST /api/sections/patch`):**
   Envie `{ "markdown": "...", "section_id": "sec-2", "new_content": "## ...", "expected_hash": "<content_hash>" }`.
   - **Regra crítica:** Nunca remova nem altere marcadores internos `<!-- block:pX-bY -->` ou imagens `![Figura N](asset://img-N)`, a menos que o usuário peça explicitamente.
5. **Exportar o PDF final (`pdf_export` / `POST /api/pdf/export`):**
   Acione a exportação apenas quando todas as edições estiverem concluídas.
6. **Encerrar sessão (`pdf_close_session` / `DELETE /api/pdf/cache/{pdf_cache_key}`):**
   Descarte o PDF da RAM do servidor ao concluir o trabalho.

## Schema de Erros Autocorrígíveis

| HTTP | Significado | Ação Esperada do Agente |
| :--- | :--- | :--- |
| `404 Not Found` | `section_id` inexistente. O corpo traz `available_section_ids` e `sections_hint`. | Escolha um `section_id` válido da lista retornada sem reiniciar a sessão. |
| `409 Conflict` | `expected_hash` divergiu do `content_hash` atual da seção. | Releia a seção via `/api/sections/read` e reaplique o patch com o novo hash. |
| `410 Gone` | `PDF_CACHE_MISS` (cache LRU expirado ou container reiniciado). | Reenvie `original_pdf_base64` na chamada de `/api/pdf/export`. |

## Benchmark de Economia de Tokens (Documento de 10 páginas, ~32.000 chars)

- **Leitura completa:** ~8.000 tokens de entrada por turno.
- **Fluxo MarkPDF (`outline` + `read` de 1 seção):** ~320 tokens no índice + ~750 tokens na seção alvo = **~1.070 tokens (~86% de economia)**.
