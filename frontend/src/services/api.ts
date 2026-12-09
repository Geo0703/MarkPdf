import type { AssetLocal, BlocoLayout, SecaoDocumento } from '../db/database';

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
  blocks?: BlocoLayout[];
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
 * Caches em memória para evitar re-codificar Base64 e re-calcular hash do mesmo PDF
 * a cada atualização em tempo real durante a sessão.
 */
const cacheBase64PorBlob = new WeakMap<Blob, Promise<string>>();
const cacheHashPorBlob = new WeakMap<Blob, Promise<string>>();
const chavesJaEnviadasAoServidor = new Set<string>();

/** Converte um Blob (PDF original) para string Base64 pura sem prefixo data:, com cache. */
function blobParaBase64(blob: Blob): Promise<string> {
  const emCache = cacheBase64PorBlob.get(blob);
  if (emCache) return emCache;

  const promessa = new Promise<string>((resolve, reject) => {
    const reader = new FileReader();
    reader.onloadend = () => {
      const resultado = typeof reader.result === 'string' ? reader.result : '';
      const base64 = resultado.includes(',') ? resultado.split(',')[1] : resultado;
      resolve(base64);
    };
    reader.onerror = () => {
      cacheBase64PorBlob.delete(blob);
      reject(new Error('Falha ao ler o PDF original do IndexedDB.'));
    };
    reader.readAsDataURL(blob);
  });

  cacheBase64PorBlob.set(blob, promessa);
  return promessa;
}

/** Calcula uma chave SHA-256 estável para o Blob (com fallback seguro fora de contexto HTTPS). */
function calcularChaveCacheBlob(blob: Blob): Promise<string> {
  const emCache = cacheHashPorBlob.get(blob);
  if (emCache) return emCache;

  const promessa = (async () => {
    const buffer = await blob.arrayBuffer();
    if (typeof crypto !== 'undefined' && crypto.subtle) {
      const digest = await crypto.subtle.digest('SHA-256', buffer);
      return Array.from(new Uint8Array(digest))
        .map((b) => b.toString(16).padStart(2, '0'))
        .join('');
    }
    // Fallback determinístico leve para ambientes HTTP locais sem WebCrypto
    const bytes = new Uint8Array(buffer);
    let hash = 2166136261;
    const passo = Math.max(1, Math.floor(bytes.length / 4096));
    for (let i = 0; i < bytes.length; i += passo) {
      hash ^= bytes[i];
      hash = Math.imul(hash, 16777619);
    }
    return `fallback-${blob.size}-${(hash >>> 0).toString(16)}`;
  })();

  cacheHashPorBlob.set(blob, promessa);
  return promessa;
}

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
 * Envia um arquivo PDF para conversão em Markdown estruturado + mapa de blocos + imagens.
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
      ].join('\n'),
      sections: [
        { id: 'sec-1', title: 'Objeto', level: 2, startLine: 3, endLine: 5 },
      ],
      blocks: [],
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
 * Exporta o PDF aplicando Patching In-Place com Reflow Dinâmico diretamente no PDF original.
 * - Utiliza cache de sessão (`pdf_cache_key`) para evitar reenvio de MBs em Base64 a cada edição.
 * - Se o servidor retornar HTTP 410 (cache expirado/reiniciado), reenvia o Base64 automaticamente.
 * - Quando `preview=true`, solicita serialização rápida sem recompactação pesada.
 */
export async function exportarMarkdownParaPdf(
  filename: string,
  markdown: string,
  assets: AssetLocal[],
  originalPdfBlob?: Blob,
  blocks?: BlocoLayout[],
  signal?: AbortSignal,
  preview = false
): Promise<{ blob: Blob; downloadName: string }> {
  const nomeSaida = filename.replace(/\.pdf$/i, '') + '-editado.pdf';

  if (USE_MOCK) {
    const conteudoSimulado = new Blob([markdown], { type: 'text/markdown;charset=utf-8' });
    return { blob: conteudoSimulado, downloadName: nomeSaida.replace(/\.pdf$/i, '.md') };
  }

  const usaPatchOriginal = Boolean(originalPdfBlob && blocks && blocks.length > 0);
  const pdfCacheKey =
    usaPatchOriginal && originalPdfBlob
      ? await calcularChaveCacheBlob(originalPdfBlob)
      : undefined;

  const enviarRequisicao = async (incluirBase64: boolean): Promise<Response> => {
    const originalPdfBase64 =
      incluirBase64 && usaPatchOriginal && originalPdfBlob
        ? await blobParaBase64(originalPdfBlob)
        : undefined;

    return fetch(`${API_URL}/api/pdf/export`, {
      method: 'POST',
      headers: { 'Content-Type': 'application/json' },
      signal,
      body: JSON.stringify({
        filename: nomeSaida,
        markdown,
        // No modo Patching In-Place as imagens já estão no PDF original, evitando trafegar Base64 à toa
        assets: usaPatchOriginal
          ? []
          : assets.map((a) => ({
              id: a.assetId,
              mime_type: a.mimeType,
              data_base64: a.dataBase64,
            })),
        options: {
          page_size: 'A4',
          margin_mm: 20,
          theme: 'clean',
        },
        original_pdf_base64: originalPdfBase64,
        pdf_cache_key: pdfCacheKey,
        preview,
        blocks: blocks ?? [],
      }),
    });
  };

  const jaEmCache = Boolean(pdfCacheKey && chavesJaEnviadasAoServidor.has(pdfCacheKey));
  let resposta = await enviarRequisicao(!jaEmCache);

  // Se o servidor reiniciou e perdeu o cache em RAM (HTTP 410), reenvia o Base64 transparentemente
  if (resposta.status === 410 && pdfCacheKey) {
    chavesJaEnviadasAoServidor.delete(pdfCacheKey);
    resposta = await enviarRequisicao(true);
  }

  if (!resposta.ok) {
    const erro = await resposta
      .json()
      .catch(() => ({ detail: 'Erro ao gerar PDF.', message: 'Erro ao gerar PDF.' }));
    throw new Error(erro.detail || erro.message || 'Não foi possível exportar o PDF.');
  }

  if (pdfCacheKey) {
    chavesJaEnviadasAoServidor.add(pdfCacheKey);
  }

  const blob = await resposta.blob();
  return { blob, downloadName: nomeSaida };
}
