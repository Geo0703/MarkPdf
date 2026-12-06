# Imagem leve com Python 3.12 + Tesseract OCR (PT/EN) + WeasyPrint
# Porta padrão 7860 garante compatibilidade direta com Hugging Face Spaces (Docker SDK)
FROM python:3.12-slim

ENV PYTHONDONTWRITEBYTECODE=1     PYTHONUNBUFFERED=1     PORT=7860

RUN apt-get update && apt-get install -y --no-install-recommends     tesseract-ocr     tesseract-ocr-por     tesseract-ocr-eng     libpango-1.0-0     libharfbuzz0b     libpangoft2-1.0-0     libcairo2     libgdk-pixbuf-2.0-0     shared-mime-info     fonts-dejavu-core     && rm -rf /var/lib/apt/lists/*

WORKDIR /app

COPY requirements.txt .
RUN pip install --no-cache-dir -r requirements.txt

COPY app ./app

EXPOSE 7860

CMD ["sh", "-c", "uvicorn app.main:app --host 0.0.0.0 --port ${PORT}"]
