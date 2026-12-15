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
