import io
import fitz  # PyMuPDF
import pytesseract
from PIL import Image


def executar_ocr_pagina(pagina: fitz.Page, idioma: str = "por+eng") -> str:
    """
    Renderiza uma página do PDF em 200 DPI e executa OCR via Tesseract.
    Usado automaticamente quando a página é escaneada (sem camada de texto).
    """
    matriz_zoom = fitz.Matrix(200 / 72, 200 / 72)
    pix = pagina.get_pixmap(matrix=matriz_zoom)
    imagem = Image.open(io.BytesIO(pix.tobytes("png")))
    texto = pytesseract.image_to_string(imagem, lang=idioma)
    return texto.strip()
