# MarkPDF — Plataforma Bidirecional PDF ↔ Markdown

Aplicação web responsiva (**Desktop + Mobile PWA**) para editar arquivos `.pdf` mantendo fidelidade visual de diagramação, converter **PDF → Markdown** (com `.zip` de imagens), gerar **PDFs a partir de Markdown** com temas CSS profissionais e automatizar edições cirúrgicas via **Servidor MCP** para agentes de IA.

- **Aplicação em produção (Front-end):** https://geo0703.github.io/MarkPdf/
- **API em produção (Back-end):** https://markpdf-api.onrender.com
- **Documentação interativa (Swagger):** https://markpdf-api.onrender.com/docs
- **Documentação técnica completa:** consulte `DOCUMENTACAO.md`

## Principais Funcionalidades (v2.0.0)

| Módulo | Descrição |
| :--- | :--- |
| **Edição In-Place com Preview Real** | Edição limpa por blocos por página com renderização real em `<canvas>` (`pdfjs-dist`), reflow cirúrgico, vetores dinâmicos e atualização automática (~350 ms). |
| **PDF → Markdown (RF-01)** | Conversão estruturada com `pymupdf4llm` + fallback OCR (`Tesseract`), modal com abas `Código .MD` / `Prévia`, contador estimado de tokens, cópia rápida e download `.md` ou `.zip` com imagens. |
| **Markdown → PDF com Temas (RF-02)** | Criação de documentos a partir de `.md` ou do zero com 5 temas CSS (`corporativo`, `academico`, `curriculo`, `tecnico`, `minimalista`), escolha `A4` / `Letter`, sanitização HTML e proteção anti-SSRF. |
| **Servidor MCP e Skill IA (RF-03)** | Pacote `mcp_server/` e `skill/SKILL.md` com leitura e edição granular por seção (`/api/sections/*`), bloqueio otimista por hash (`HTTP 409`) e economia de tokens. |
| **Organizador de Páginas (RF-05)** | Reordenação, rotação (90°/180°/270°), exclusão e mesclagem (merge) de páginas diretamente no workspace (`/api/pdf/pages/transform`). |
| **Tabelas GFM e Overlays (RF-06)** | Suporte a tabelas Markdown GFM e inserção de imagens ou assinatura desenhada/enviada (PNG/JPEG) posicionada em coordenadas percentuais sobre o PDF. |
| **Diff Visual e Histórico Local (RF-07)** | Comparador visual de alterações linha a linha no navegador e snapshots automáticos/manuais persistidos em IndexedDB (`Dexie v2`) com restauração em um clique. |
| **Privacidade Ativa LGPD + AES-256 (RF-08)** | Tarja preta definitiva via sintaxe `||dado sensível||` (remoção física do texto no PDF), criptografia AES-256 com senha no download e botão de descarte imediato da RAM do servidor (`DELETE /api/pdf/cache/{key}`). |

## Arquitetura do Monorepo

| Diretório | Responsabilidade |
| :--- | :--- |
| `frontend/` | SPA/PWA em **React 18 + Vite 6 + TypeScript**, CSS modular em **Metodologia BEM**, visualização via `pdfjs-dist` e persistência local em **IndexedDB (`Dexie.js` v2)**. |
| `backend/` | API stateless em **Python 3.12 + FastAPI** (Docker) com `PyMuPDF`, `pymupdf4llm`, `Tesseract OCR (por+eng)` e `WeasyPrint`. |
| `mcp_server/` | Servidor **Model Context Protocol (MCP)** em Python que expõe 6 ferramentas para edição cirúrgica de PDFs por agentes de IA. |
| `skill/` | Especificação `SKILL.md` com protocolo de uso econômico em tokens, contratos de erro e exemplos para agentes. |
| `.github/workflows/` | Pipelines de CI do back-end (`ci-backend.yml`) e build/deploy contínuo do front-end no GitHub Pages (`deploy-frontend.yml`). |

## Diagrama de Arquitetura

Visualização interativa também disponível em [GitDiagram — geo0703/markpdf](https://gitdiagram.com/geo0703/markpdf).

```mermaid
flowchart TD

subgraph group_frontend_workspace["Frontend Workspace"]
  node_app_root["App Root<br/>[App.tsx]"]
  node_home_upload["Home Upload<br/>[HomeUpload.tsx]"]
  node_editor_workspace["Editor Workspace"]
  node_markdown_editor["Markdown Editor<br/>[MarkdownEditor.tsx]"]
  node_pdf_preview["PDF Preview<br/>[PdfPreview.tsx]"]
  node_page_organizer["Page Organizer<br/>[PageOrganizer.tsx]"]
  node_md_export_modal["Markdown Export Modal<br/>[MdExportModal.tsx]"]
  node_signature_pad["Signature Pad"]
  node_diff_viewer["Diff Viewer<br/>[DiffViewer.tsx]"]
  node_text_diff["Text Diff<br/>[textDiff.ts]"]
  node_block_markdown["Block Markdown<br/>[blockMarkdown.ts]"]
  node_api_client["API Client<br/>[api.ts]"]
end

subgraph group_browser_storage["Browser Storage"]
  node_local_db[("IndexedDB Documents<br/>[database.ts]")]
  node_document_repo["Document Repository"]
end

subgraph group_backend_api["Backend API"]
  node_api_main["FastAPI App<br/>[main.py]"]
  node_pdf_router["PDF Router<br/>[pdf_router.py]"]
  node_markdown_router["Markdown Router<br/>[markdown_router.py]"]
  node_sections_router["Sections Router<br/>[sections_router.py]"]
  node_pdf_schemas["PDF Schemas<br/>[pdf_schemas.py]"]
end

subgraph group_backend_engine["Backend Processing Engine"]
  node_pdf_parser["PDF Parser<br/>[pdf_parser.py]"]
  node_pdf_builder["PDF Builder<br/>[pdf_builder.py]"]
  node_pdf_to_markdown_svc["PDF to Markdown"]
  node_markdown_pdf_svc["Markdown to PDF"]
  node_page_manager["Page Manager"]
  node_pdf_cache[("PDF Cache<br/>[pdf_cache.py]")]
  node_ocr_service["OCR Service<br/>[ocr_service.py]"]
end

subgraph group_ai_automation["AI Automation"]
  node_mcp_server["MCP Server<br/>[server.py]"]
end

node_user(("User"))
node_ai_agent(("AI Agent"))

node_user -.->|"uploads documents"| node_home_upload
node_ai_agent -.->|"invokes tools"| node_mcp_server
node_app_root -->|"renders"| node_home_upload
node_app_root -->|"renders"| node_editor_workspace
node_home_upload -->|"calls"| node_api_client
node_home_upload -->|"calls"| node_document_repo
node_home_upload -->|"renders"| node_md_export_modal
node_editor_workspace -->|"renders"| node_markdown_editor
node_editor_workspace -->|"renders"| node_pdf_preview
node_editor_workspace -->|"renders"| node_md_export_modal
node_editor_workspace -->|"renders"| node_signature_pad
node_editor_workspace -->|"renders"| node_diff_viewer
node_editor_workspace -->|"calls"| node_api_client
node_editor_workspace -->|"calls"| node_document_repo
node_editor_workspace -->|"calls"| node_block_markdown
node_markdown_editor -->|"imports"| node_block_markdown
node_pdf_preview -->|"renders"| node_page_organizer
node_diff_viewer -->|"imports"| node_text_diff
node_document_repo -->|"reads writes"| node_local_db
node_api_client -->|"HTTP calls"| node_pdf_router
node_api_main -->|"registers"| node_pdf_router
node_api_main -->|"registers"| node_markdown_router
node_api_main -->|"registers"| node_sections_router
node_pdf_router -->|"delegates to"| node_pdf_parser
node_pdf_router -->|"delegates to"| node_pdf_builder
node_pdf_router -->|"delegates to"| node_pdf_to_markdown_svc
node_pdf_router -->|"delegates to"| node_page_manager
node_pdf_router -->|"uses"| node_pdf_cache
node_pdf_router -->|"imports"| node_pdf_schemas
node_markdown_router -->|"delegates to"| node_markdown_pdf_svc
node_sections_router -->|"delegates to"| node_pdf_parser
node_markdown_pdf_svc -->|"imports"| node_pdf_builder
node_pdf_to_markdown_svc -->|"delegates to"| node_pdf_parser
node_pdf_to_markdown_svc -->|"delegates to"| node_ocr_service
node_pdf_parser -->|"delegates to"| node_ocr_service
node_page_manager -->|"imports"| node_pdf_builder
node_page_manager -->|"imports"| node_pdf_cache
node_page_manager -->|"imports"| node_pdf_parser
node_mcp_server -.->|"HTTP calls"| node_sections_router

click node_app_root "https://github.com/geo0703/markpdf/blob/main/frontend/src/App.tsx"
click node_home_upload "https://github.com/geo0703/markpdf/blob/main/frontend/src/pages/HomeUpload/HomeUpload.tsx"
click node_editor_workspace "https://github.com/geo0703/markpdf/blob/main/frontend/src/pages/EditorWorkspace/EditorWorkspace.tsx"
click node_markdown_editor "https://github.com/geo0703/markpdf/blob/main/frontend/src/components/MarkdownEditor/MarkdownEditor.tsx"
click node_pdf_preview "https://github.com/geo0703/markpdf/blob/main/frontend/src/components/PdfPreview/PdfPreview.tsx"
click node_page_organizer "https://github.com/geo0703/markpdf/blob/main/frontend/src/components/PageOrganizer/PageOrganizer.tsx"
click node_md_export_modal "https://github.com/geo0703/markpdf/blob/main/frontend/src/components/MdExportModal/MdExportModal.tsx"
click node_signature_pad "https://github.com/geo0703/markpdf/blob/main/frontend/src/components/SignaturePadModal/SignaturePadModal.tsx"
click node_diff_viewer "https://github.com/geo0703/markpdf/blob/main/frontend/src/components/DiffViewer/DiffViewer.tsx"
click node_text_diff "https://github.com/geo0703/markpdf/blob/main/frontend/src/utils/textDiff.ts"
click node_block_markdown "https://github.com/geo0703/markpdf/blob/main/frontend/src/utils/blockMarkdown.ts"
click node_api_client "https://github.com/geo0703/markpdf/blob/main/frontend/src/services/api.ts"
click node_local_db "https://github.com/geo0703/markpdf/blob/main/frontend/src/db/database.ts"
click node_document_repo "https://github.com/geo0703/markpdf/blob/main/frontend/src/db/documentRepository.ts"
click node_api_main "https://github.com/geo0703/markpdf/blob/main/backend/app/main.py"
click node_pdf_router "https://github.com/geo0703/markpdf/blob/main/backend/app/routers/pdf_router.py"
click node_markdown_router "https://github.com/geo0703/markpdf/blob/main/backend/app/routers/markdown_router.py"
click node_sections_router "https://github.com/geo0703/markpdf/blob/main/backend/app/routers/sections_router.py"
click node_pdf_schemas "https://github.com/geo0703/markpdf/blob/main/backend/app/schemas/pdf_schemas.py"
click node_pdf_parser "https://github.com/geo0703/markpdf/blob/main/backend/app/services/pdf_parser.py"
click node_pdf_builder "https://github.com/geo0703/markpdf/blob/main/backend/app/services/pdf_builder.py"
click node_pdf_to_markdown_svc "https://github.com/geo0703/markpdf/blob/main/backend/app/services/pdf_to_markdown_service.py"
click node_markdown_pdf_svc "https://github.com/geo0703/markpdf/blob/main/backend/app/services/markdown_pdf_service.py"
click node_page_manager "https://github.com/geo0703/markpdf/blob/main/backend/app/services/page_manager_service.py"
click node_pdf_cache "https://github.com/geo0703/markpdf/blob/main/backend/app/services/pdf_cache.py"
click node_ocr_service "https://github.com/geo0703/markpdf/blob/main/backend/app/services/ocr_service.py"
click node_mcp_server "https://github.com/geo0703/markpdf/blob/main/mcp_server/server.py"

classDef toneNeutral fill:#f8fafc,stroke:#334155,stroke-width:1.5px,color:#0f172a
classDef toneBlue fill:#dbeafe,stroke:#2563eb,stroke-width:1.5px,color:#172554
classDef toneAmber fill:#fef3c7,stroke:#d97706,stroke-width:1.5px,color:#78350f
classDef toneMint fill:#dcfce7,stroke:#16a34a,stroke-width:1.5px,color:#14532d
classDef toneRose fill:#ffe4e6,stroke:#e11d48,stroke-width:1.5px,color:#881337
classDef toneIndigo fill:#e0e7ff,stroke:#4f46e5,stroke-width:1.5px,color:#312e81
classDef toneTeal fill:#ccfbf1,stroke:#0f766e,stroke-width:1.5px,color:#134e4a
class node_app_root,node_home_upload,node_editor_workspace,node_markdown_editor,node_pdf_preview,node_page_organizer,node_md_export_modal,node_signature_pad,node_diff_viewer,node_text_diff,node_block_markdown,node_api_client,node_user toneBlue
class node_local_db,node_document_repo toneAmber
class node_api_main,node_pdf_router,node_markdown_router,node_sections_router,node_pdf_schemas toneMint
class node_pdf_parser,node_pdf_builder,node_pdf_to_markdown_svc,node_markdown_pdf_svc,node_page_manager,node_pdf_cache,node_ocr_service toneRose
class node_mcp_server,node_ai_agent toneIndigo
```

## Como Rodar Localmente

### 1. Stack completa (Front-end + Back-end com Docker Compose)

Na raiz do repositório:

```bash
docker compose up --build
```

- **Front-end:** `http://localhost:5173`
- **API FastAPI (Swagger):** `http://localhost:8000/docs`
- **Healthcheck:** `http://localhost:8000/api/health`

### 2. Somente Front-end (modo demonstração com Mock)

```bash
cd frontend
cp .env.example .env
npm install
npm run dev
```

### 3. Back-end local sem Docker (Linux/WSL)

Requer `tesseract-ocr`, `tesseract-ocr-por` e bibliotecas de sistema do `WeasyPrint` (`libcairo2`, `libpango-1.0-0`, `libgdk-pixbuf-2.0-0`):

```bash
cd backend
python3 -m venv .venv
source .venv/bin/activate
pip install -r requirements.txt
uvicorn app.main:app --reload --port 8000
```

### 4. Servidor MCP (Agentes de IA)

```bash
pip install -r mcp_server/requirements.txt
MARKPDF_API_URL=http://localhost:8000 python -m mcp_server.server
```

## Testes Automatizados

### Back-end (Pytest — 39 testes)

```bash
cd backend
PYTHONPATH=. pytest -v
```

### Front-end (Vitest + TypeScript + Build)

```bash
cd frontend
npm test -- --run
npx tsc --noEmit
npm run build
```

> **Nota sobre Node 18:** caso execute `npm run build` em Node 18, utilize `NODE_OPTIONS=--experimental-global-webcrypto npm run build`. O ambiente recomendado e utilizado no CI é **Node 20+**.

## Variáveis de Ambiente e Deploy

### Front-end (GitHub Actions / GitHub Pages)

Ative `Settings → Pages → Source: GitHub Actions` e configure as variáveis do repositório:

| Variável | Exemplo (Produção) | Descrição |
| :--- | :--- | :--- |
| `VITE_API_URL` | `https://markpdf-api.onrender.com` | URL base da API FastAPI (sem barra final). |
| `VITE_USE_MOCK` | `false` | Usa `true` apenas para demonstração local sem back-end. |

### Back-end (Render / Hugging Face Spaces — Docker)

Crie um serviço Docker apontando para `backend/Dockerfile` (porta dinâmica `$PORT`, padrão `7860`) e configure:

| Variável | Exemplo (Produção) | Descrição |
| :--- | :--- | :--- |
| `ALLOWED_ORIGINS` | `https://geo0703.github.io,http://localhost:5173` | Lista separada por vírgula de origens CORS autorizadas. |

## Convenções do Projeto

- **CSS:** Metodologia **BEM** estrita (`bloco__elemento--modificador`), com folha de estilo dedicada por componente.
- **Gitflow:** branches `main` (produção), `develop` (integração), `feature/*` e `fix/*`, com **Conventional Commits em português**.
- **Documentação:** veja `DOCUMENTACAO.md` para referência técnica completa de arquitetura, API REST, motores internos, segurança e testes.
