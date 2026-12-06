---
name: markpdf-section-editor
description: Edita seções específicas de documentos PDF convertidos no MarkPDF economizando tokens ao ler apenas o índice e aplicar patches pontuais.
---

# MarkPDF — Skill de Edição Econômica em Tokens

## Objetivo
Permitir que um agente de IA consulte e edite documentos gerenciados pelo **MarkPDF** sem carregar o arquivo PDF binário nem o Markdown completo em cada interação.

## Fluxo Obrigatório (Economia de Tokens)

1. **Obter apenas o índice (`POST /api/sections/outline`):**
   Envie o documento para receber somente a lista de seções (`id`, `title`, `level`, `startLine`, `endLine`).
2. **Selecionar somente a seção alvo:**
   Identifique qual `section_id` precisa ser alterado e leia apenas aquele trecho.
3. **Aplicar patch determinístico (`POST /api/sections/patch`):**
   Envie `{ "markdown": "...", "section_id": "sec-2", "new_content": "## ..." }`.
   - **Regra crítica:** Nunca remova nem altere marcadores de imagem no formato `![Figura N](asset://img-N)`, a menos que o usuário peça explicitamente.
4. **Exportar o PDF final (`POST /api/pdf/export`):**
   Acione o endpoint de exportação apenas quando todas as edições estiverem aprovadas.
