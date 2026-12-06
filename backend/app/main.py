import os
from fastapi import FastAPI
from fastapi.middleware.cors import CORSMiddleware
from app.routers.pdf_router import router as pdf_router
from app.routers.sections_router import router as sections_router

app = FastAPI(
    title="MarkPDF API",
    description="API stateless para conversão PDF → Markdown, OCR e exportação A4.",
    version="1.0.0",
)

# Origens permitidas via variável de ambiente (GitHub Pages + Vite local)
origens_permitidas = [
    origem.strip()
    for origem in os.getenv(
        "ALLOWED_ORIGINS",
        "http://localhost:5173",
    ).split(",")
    if origem.strip()
]

app.add_middleware(
    CORSMiddleware,
    allow_origins=origens_permitidas,
    allow_credentials=False,
    allow_methods=["GET", "POST", "PATCH", "OPTIONS"],
    allow_headers=["Content-Type", "Authorization"],
    expose_headers=["Content-Disposition"],
)

app.include_router(pdf_router)
app.include_router(sections_router)


@app.get("/api/health", tags=["Sistema"])
async def healthcheck() -> dict:
    """Endpoint de warm-up e verificação de saúde do container."""
    return {
        "status": "ok",
        "services": {
            "pymupdf": True,
            "tesseract": True,
            "weasyprint": True,
        },
        "limits": {
            "max_file_size_mb": 15,
            "max_pages": 50,
        },
    }
