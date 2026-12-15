from typing import Literal
from pydantic import BaseModel, Field, field_validator


class SecaoDocumento(BaseModel):
    """Representa um título/seção extraído do Markdown para navegação, Skill IA e MCP."""
    id: str
    title: str
    level: int
    startLine: int
    endLine: int
    preview: str = ""
    char_count: int = 0
    content_hash: str = ""
    page: int | None = None


class BlocoLayout(BaseModel):
    """Metadados espaciais e tipográficos de um bloco de texto ou tabela no PDF original."""
    id: str
    page: int
    bbox: list[float]  # [x0, y0, x1, y1] em pontos PDF
    font_size: float
    font_family: Literal["serif", "sans-serif", "monospace"] = "sans-serif"
    color: str = "#111111"
    align: Literal["left", "center", "right", "justify"] = "left"
    original_markdown: str
    block_type: Literal["text", "table"] = "text"
    read_only: bool = False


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


class OverlayItem(BaseModel):
    """Imagem ou assinatura posicionada sobre uma página em coordenadas percentuais (RF-06)."""
    id: str
    page: int = Field(ge=1)
    type: Literal["image", "signature"] = "signature"
    x_pct: float = Field(ge=0.0, le=100.0)
    y_pct: float = Field(ge=0.0, le=100.0)
    width_pct: float = Field(gt=0.0, le=100.0)
    height_pct: float = Field(gt=0.0, le=100.0)
    data_base64: str
    mime_type: Literal["image/png", "image/jpeg"] = "image/png"


class SecurityOptions(BaseModel):
    """Opções de criptografia AES-256 aplicadas exclusivamente no download final (RF-08)."""
    user_password: str = Field(min_length=4, max_length=128)
    owner_password: str | None = Field(default=None, max_length=128)
    allow_print: bool = True
    allow_copy: bool = True


class ExportPdfRequest(BaseModel):
    """
    Payload recebido no endpoint POST /api/pdf/export.
    Quando `original_pdf_base64` (ou `pdf_cache_key` em cache) e `blocks` são informados,
    aplica Patching In-Place com Reflow Dinâmico diretamente no PDF original.
    Suporta overlays de imagens/assinaturas (RF-06) e tarjas LGPD / senha AES-256 (RF-08).
    """
    filename: str
    markdown: str
    assets: list[ExportAssetInput] = Field(default_factory=list)
    options: ExportOptions = Field(default_factory=ExportOptions)
    original_pdf_base64: str | None = None
    pdf_cache_key: str | None = None
    preview: bool = False
    blocks: list[BlocoLayout] = Field(default_factory=list)
    overlays: list[OverlayItem] = Field(default_factory=list)
    security: SecurityOptions | None = None

    @field_validator("overlays")
    @classmethod
    def validar_limite_overlays(cls, valor: list[OverlayItem]) -> list[OverlayItem]:
        """Garante o limite máximo de 10 overlays por documento (RN-06.2)."""
        if len(valor) > 10:
            raise ValueError("Máximo de 10 overlays (imagens/assinaturas) por documento.")
        return valor


class PdfToMarkdownStats(BaseModel):
    """Estatísticas de tamanho e estimativa de tokens do Markdown extraído (RF-01)."""
    chars: int
    words: int
    estimated_tokens: int


class PdfToMarkdownResponse(BaseModel):
    """Resposta JSON do endpoint POST /api/pdf/to-markdown (RF-01)."""
    filename: str
    markdown: str
    page_count: int
    extraction_mode: Literal["native_text", "ocr", "hybrid"]
    stats: PdfToMarkdownStats
    images: list[AssetImagem] = Field(default_factory=list)


TemaMarkdownPdf = Literal[
    "corporativo",
    "academico",
    "curriculo",
    "tecnico",
    "minimalista",
]


class MarkdownToPdfRequest(BaseModel):
    """Payload do endpoint POST /api/markdown/to-pdf com suporte a temas visuais (RF-02)."""
    filename: str = "documento.pdf"
    markdown: str
    theme: TemaMarkdownPdf = "corporativo"
    page_size: Literal["A4", "Letter"] = "A4"
    margin_mm: int = Field(default=20, ge=8, le=40)
    header_text: str | None = Field(default=None, max_length=120)
    footer_page_numbers: bool = True
    preview: bool = False
    overlays: list[OverlayItem] = Field(default_factory=list)
    security: SecurityOptions | None = None

    @field_validator("overlays")
    @classmethod
    def validar_limite_overlays_md(cls, valor: list[OverlayItem]) -> list[OverlayItem]:
        """Garante o limite máximo de 10 overlays por documento (RN-06.2)."""
        if len(valor) > 10:
            raise ValueError("Máximo de 10 overlays (imagens/assinaturas) por documento.")
        return valor


class OutlineRequest(BaseModel):
    """Payload para extrair somente o índice de seções (Skill IA / MCP - economia de tokens)."""
    markdown: str


class SectionReadRequest(BaseModel):
    """Payload para ler exclusivamente o conteúdo Markdown de uma seção específica (RF-03)."""
    markdown: str
    section_id: str


class SectionReadResponse(BaseModel):
    """Conteúdo isolado de uma seção com seu hash de integridade (RF-03)."""
    section_id: str
    title: str
    level: int
    startLine: int
    endLine: int
    content_hash: str
    markdown: str


class SectionPatchRequest(BaseModel):
    """Payload para atualizar apenas uma seção específica com verificação opcional de concorrência."""
    markdown: str
    section_id: str
    new_content: str
    expected_hash: str | None = None


class PageTransformResponse(BaseModel):
    """Resposta do endpoint POST /api/pdf/pages/transform (RF-05)."""
    filename: str
    page_count: int
    pdf_base64: str
    pdf_cache_key: str
    markdown: str
    sections: list[SecaoDocumento]
    blocks: list[BlocoLayout]
