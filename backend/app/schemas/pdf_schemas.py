from typing import Literal
from pydantic import BaseModel, Field


class SecaoDocumento(BaseModel):
    """Representa um título/seção extraído do Markdown para navegação e Skill IA."""
    id: str
    title: str
    level: int
    startLine: int
    endLine: int


class BlocoLayout(BaseModel):
    """Metadados espaciais e tipográficos de um bloco de texto no PDF original."""
    id: str
    page: int
    bbox: list[float]  # [x0, y0, x1, y1] em pontos PDF
    font_size: float
    font_family: Literal["serif", "sans-serif", "monospace"] = "sans-serif"
    color: str = "#111111"
    align: Literal["left", "center", "right", "justify"] = "left"
    original_markdown: str


class AssetImagem(BaseModel):
    """Imagem embutida extraída do PDF e codificada em Base64."""
    id: str
    filename: str
    mime_type: str
    page: int
    data_base64: str


class ParsePdfResponse(BaseModel):
    """Resposta padronizada do endpoint POST /api/pdf/parse."""
    filename: str
    page_count: int
    extraction_mode: Literal["native_text", "ocr", "hybrid"]
    ocr_pages: list[int]
    warnings: list[str]
    markdown: str
    sections: list[SecaoDocumento]
    assets: list[AssetImagem]
    blocks: list[BlocoLayout] = Field(default_factory=list)


class ExportAssetInput(BaseModel):
    """Asset enviado pelo front-end para recompor imagens no fallback WeasyPrint."""
    id: str
    mime_type: str
    data_base64: str


class ExportOptions(BaseModel):
    """Opções de página para fallback WeasyPrint."""
    page_size: str = Field(default="A4")
    margin_mm: int = Field(default=20, ge=5, le=40)
    theme: str = Field(default="clean")


class ExportPdfRequest(BaseModel):
    """
    Payload recebido no endpoint POST /api/pdf/export.
    Quando `original_pdf_base64` (ou `pdf_cache_key` em cache) e `blocks` são informados,
    aplica Patching In-Place com Reflow Dinâmico diretamente no PDF original.
    Quando `preview=True`, prioriza baixa latência (sem garbage collection/recompactação pesada).
    """
    filename: str
    markdown: str
    assets: list[ExportAssetInput] = Field(default_factory=list)
    options: ExportOptions = Field(default_factory=ExportOptions)
    original_pdf_base64: str | None = None
    pdf_cache_key: str | None = None
    preview: bool = False
    blocks: list[BlocoLayout] = Field(default_factory=list)


class OutlineRequest(BaseModel):
    """Payload para extrair somente o índice de seções (Skill IA - economia de tokens)."""
    markdown: str


class SectionPatchRequest(BaseModel):
    """Payload para atualizar apenas uma seção específica sem reenviar o documento todo."""
    markdown: str
    section_id: str
    new_content: str
