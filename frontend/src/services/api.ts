import type { AssetLocal, SecaoDocumento } from '../db/database';

/**
 * Contrato de resposta do endpoint POST /api/pdf/parse.
 */
export interface ParsePdfResponse {
  filename: string;
  page_count: number;
  extraction_mode: 'native_text' | 'ocr' | 'hybrid';
  ocr_pages: number[];
  warnings: string[];
  markdown: string;
  sections: SecaoDocumento[];
  assets: Array<{
    id: string;
    filename: string;
    mime_type: string;
    page: number;
    data_base64: string;
  }>;
}

const API_URL = import.meta.env.VITE_API_URL ?? 'http://localhost:8000';
const USE_MOCK = (import.meta.env.VITE_USE_MOCK ?? 'true') === 'true';

/**
 * Verifica se a API está pronta e dispara o warm-up do container em produção.
 */
export async function verificarSaudeApi(): Promise<boolean> {
  if (USE_MOCK) return true;

  try {
    const resposta = await fetch(`${API_URL}/api/health`);
    return resposta.ok;
  } catch {
    return false;
  }
}

/**
 * Envia um arquivo PDF para conversão em Markdown estruturado + extração de imagens.
 */
export async function converterPdfParaMarkdown(
  arquivo: File,
  ocrMode: 'auto' | 'force' | 'off' = 'auto'
): Promise<ParsePdfResponse> {
  if (USE_MOCK) {
    await new Promise((resolve) => setTimeout(resolve, 600));

    return {
      filename: arquivo.name,
      page_count: 2,
      extraction_mode: ocrMode === 'force' ? 'ocr' : 'native_text',
      ocr_pages: ocrMode === 'force' ? [1, 2] : [],
      warnings: ocrMode === 'force' ? ['Documento reprocessado via OCR (simulação).'] : [],
      markdown: [
        `# ${arquivo.name.replace(/\.pdf$/i, '')}`,
        '',
        '## 1. Objeto',
        '',
        '- Documento convertido em **modo demonstração local**.',
        '- Edite qualquer linha à esquerda e acompanhe o preview A4 em tempo real.',
        '',
        '| Serviço | Valor |',
        '| :--- | :--- |',
        '| Conversão PDF → Markdown | Ativo |',
        '| Persistência IndexedDB | Ativo |',
      ].join('\n'),
      sections: [
        { id: 'sec-1', title: 'Objeto', level: 2, startLine: 3, endLine: 11 },
      ],
      assets: [],
    };
  }

  const formData = new FormData();
  formData.append('file', arquivo);
  formData.append('ocr_mode', ocrMode);
  formData.append('ocr_lang', 'por+eng');

  const resposta = await fetch(`${API_URL}/api/pdf/parse`, {
    method: 'POST',
    body: formData,
  });

  if (!resposta.ok) {
    const erro = await resposta.json().catch(() => ({ message: 'Falha ao processar PDF.' }));
    throw new Error(erro.message || 'Erro inesperado ao converter o arquivo.');
  }

  return resposta.json();
}

/**
 * Envia o Markdown editado e os assets de imagem para gerar o novo arquivo .pdf.
 * No modo mock, gera um Blob de demonstração ou aciona a impressão A4 limpa.
 */
export async function exportarMarkdownParaPdf(
  filename: string,
  markdown: string,
  assets: AssetLocal[]
): Promise<{ blob: Blob; downloadName: string }> {
  const nomeSaida = filename.replace(/\.pdf$/i, '') + '-editado.pdf';

  if (USE_MOCK) {
    // Em modo mock (sem back-end), permite validar o fluxo de download sem erro
    const conteudoSimulado = new Blob([markdown], { type: 'text/markdown;charset=utf-8' });
    return { blob: conteudoSimulado, downloadName: nomeSaida.replace(/\.pdf$/i, '.md') };
  }

  const resposta = await fetch(`${API_URL}/api/pdf/export`, {
    method: 'POST',
    headers: { 'Content-Type': 'application/json' },
    body: JSON.stringify({
      filename: nomeSaida,
      markdown,
      assets: assets.map((a) => ({
        id: a.assetId,
        mime_type: a.mimeType,
        data_base64: a.dataBase64,
      })),
      options: {
        page_size: 'A4',
        margin_mm: 20,
        theme: 'clean',
      },
    }),
  });

  if (!resposta.ok) {
    const erro = await resposta.json().catch(() => ({ message: 'Erro ao gerar PDF.' }));
    throw new Error(erro.message || 'Não foi possível exportar o PDF.');
  }

  const blob = await resposta.blob();
  return { blob, downloadName: nomeSaida };
}
