# MarkPDF — Editor de PDF em Markdown com Preview em Tempo Real

Aplicação web responsiva (**Desktop + Mobile PWA**) para converter arquivos `.pdf` em Markdown estruturado (`.md`), editar o conteúdo com visualização em tempo real em formato A4 e exportar novamente para `.pdf` — preservando títulos, tabelas e imagens extraídas.

## Arquitetura

- **Front-end (`frontend/`):** React + Vite + TypeScript, estilização modular na **Metodologia BEM**, histórico persistente em **IndexedDB (`Dexie.js`)** e suporte a **PWA**, publicado no **GitHub Pages**.
- **Back-end (`backend/`):** Python 3.12 + **FastAPI** em Docker (`PyMuPDF` / `pymupdf4llm`, `Tesseract OCR` e `WeasyPrint`), pronto para rodar em **Hugging Face Spaces (Docker)** ou **Render**.
- **Módulo IA / Skill (`skill/`):** Endpoints granulares por seção (`/api/sections/outline` e `/api/sections/patch`) acompanhados de `SKILL.md` para edição assistida por IA economizando tokens.

## Como rodar localmente

### Somente Front-end (modo demonstração com Mock)
```bash
cd frontend
cp .env.example .env
npm install
npm run dev
```

### Stack completa (Front-end + Back-end com Docker)
```bash
docker compose up --build
```
- Front-end: `http://localhost:5173`
- API FastAPI (Swagger): `http://localhost:8000/docs`

## Deploy

1. **GitHub Pages (Front-end):** Ative `Settings → Pages → Source: GitHub Actions` e configure as variáveis de repositório `VITE_API_URL` e `VITE_USE_MOCK`.
2. **Back-end (Docker):** Crie um Space Docker no Hugging Face Spaces (ou Web Service Docker no Render) apontando para `backend/Dockerfile` e defina `ALLOWED_ORIGINS=https://SEU-USUARIO.github.io`.
