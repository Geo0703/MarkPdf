import type {
  AssetLocal,
  BlocoLayout,
  OverlayItem,
  SecaoDocumento,
  TemaMarkdownPdf,
} from '../db/database';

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

/** Contrato de resposta do endpoint POST /api/pdf/to-markdown (RF-01). */
export interface PdfToMarkdownResponse {
  filename: string;
  markdown: string;
  page_count: number;
  extraction_mode: 'native_text' | 'ocr' | 'hybrid';
  stats: {
    chars: number;
    words: number;
    estimated_tokens: number;
  };
  images: Array<{
    id: string;
    filename: string;
    mime_type: string;
    page: number;
    data_base64: string;
  }>;
}

/** Opções de criptografia AES-256 enviadas apenas no download final (RF-08). */
export interface SecurityOptions {
  user_password: string;
  owner_password?: string;
  allow_print: boolean;
  allow_copy: boolean;
}

/** Contrato de resposta do endpoint POST /api/pdf/pages/transform (RF-05). */
export interface PageTransformResponse {
  filename: string;
  page_count: number;
  pdf_base64: string;
  pdf_cache_key: string;
  markdown: string;
  sections: SecaoDocumento[];
  blocks: BlocoLayout[];
}

const API_URL = import.meta.env.VITE_API_URL ?? 'http://localhost:8000';
const USE_MOCK = (import.meta.env.VITE_USE_MOCK ?? 'true') === 'true';

/** Intervalos progressivos (ms) para absorver o cold start do Render Free sem erro ao usuário */
const ATRASOS_RETRY_COLD_START_MS = [2500, 5000, 8000];
const STATUS_TRANSITORIOS_COLD_START = new Set([502, 503, 504]);

const cacheBase64PorBlob = new WeakMap<Blob, Promise<string>>();
const cacheHashPorBlob = new WeakMap<Blob, Promise<string>>();
const chavesJaEnviadasAoServidor = new Set<string>();

/** Aguarda um intervalo em milissegundos respeitando cancelamento via AbortSignal. */
function aguardarComAbort(ms: number, signal?: AbortSignal): Promise<void> {
  return new Promise((resolve, reject) => {
    if (signal?.aborted) {
      reject(new DOMException('Operação cancelada.', 'AbortError'));
      return;
    }
    const timer = setTimeout(() => {
      signal?.removeEventListener('abort', aoCancelar);
      resolve();
    }, ms);
    const aoCancelar = () => {
      clearTimeout(timer);
      reject(new DOMException('Operação cancelada.', 'AbortError'));
    };
    signal?.addEventListener('abort', aoCancelar, { once: true });
  });
}

/**
 * Executa `fetch` com retry automático para absorver o cold start do Render Free
 * (erros de rede `Failed to fetch` ou HTTP 502/503/504), notificando a UI via `onStatus`.
 */
async function fetchComRetryColdStart(
  url: string,
  criarInit: () => RequestInit,
  onStatus?: (mensagem: string) => void,
  signal?: AbortSignal
): Promise<Response> {
  let ultimoErro: unknown = null;

  for (let tentativa = 0; tentativa <= ATRASOS_RETRY_COLD_START_MS.length; tentativa += 1) {
    try {
      const resposta = await fetch(url, criarInit());
      if (
        !STATUS_TRANSITORIOS_COLD_START.has(resposta.status) ||
        tentativa === ATRASOS_RETRY_COLD_START_MS.length
      ) {
        return resposta;
      }
      onStatus?.('Acordando servidor...');
      await aguardarComAbort(ATRASOS_RETRY_COLD_START_MS[tentativa], signal);
    } catch (erro) {
      if (erro instanceof DOMException && erro.name === 'AbortError') {
        throw erro;
      }
      ultimoErro = erro;
      if (tentativa === ATRASOS_RETRY_COLD_START_MS.length) {
        break;
      }
      onStatus?.('Acordando servidor...');
      await aguardarComAbort(ATRASOS_RETRY_COLD_START_MS[tentativa], signal);
    }
  }

  throw new Error(
    ultimoErro instanceof Error
      ? 'O servidor está iniciando ou indisponível no momento. Tente novamente em alguns segundos.'
      : 'Falha de conexão com o servidor.'
  );
}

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
export function calcularChaveCacheBlob(blob: Blob): Promise<string> {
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

/** Verifica se a API está pronta e dispara o warm-up do container em produção. */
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
  ocrMode: 'auto' | 'force' | 'off' = 'auto',
  onStatus?: (mensagem: string) => void
): Promise<ParsePdfResponse> {
  if (USE_MOCK) {
    await new Promise((resolve) => setTimeout(resolve, 400));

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
      sections: [{ id: 'sec-1', title: 'Objeto', level: 2, startLine: 3, endLine: 5 }],
      blocks: [],
      assets: [],
    };
  }

  const resposta = await fetchComRetryColdStart(
    `${API_URL}/api/pdf/parse`,
    () => {
      const formData = new FormData();
      formData.append('file', arquivo);
      formData.append('ocr_mode', ocrMode);
      formData.append('ocr_lang', 'por+eng');
      return { method: 'POST', body: formData };
    },
    onStatus
  );

  if (!resposta.ok) {
    const erro = await resposta.json().catch(() => ({ message: 'Falha ao processar PDF.' }));
    throw new Error(erro.detail || erro.message || 'Erro inesperado ao converter o arquivo.');
  }

  return resposta.json();
}

/**
 * Converte um PDF diretamente em Markdown limpo (RF-01) usando `POST /api/pdf/to-markdown`.
 * Retorna objeto JSON com estatísticas (caracteres, palavras, tokens) e imagens opcionais.
 */
export async function converterPdfParaMarkdownAvancado(
  arquivo: File | Blob,
  filename: string,
  opcoes: {
    includePageBreaks?: boolean;
    includeImages?: boolean;
    ocrFallback?: boolean;
  } = {},
  onStatus?: (mensagem: string) => void
): Promise<PdfToMarkdownResponse> {
  if (USE_MOCK) {
    const md = `# ${filename.replace(/\.pdf$/i, '')}\n\nConteúdo convertido em modo demonstração.\n`;
    return {
      filename: filename.replace(/\.pdf$/i, '') + '.md',
      markdown: md,
      page_count: 1,
      extraction_mode: 'native_text',
      stats: {
        chars: md.length,
        words: md.split(/\s+/).filter(Boolean).length,
        estimated_tokens: Math.ceil(md.length / 4),
      },
      images: [],
    };
  }

  const resposta = await fetchComRetryColdStart(
    `${API_URL}/api/pdf/to-markdown`,
    () => {
      const formData = new FormData();
      formData.append('file', arquivo, filename);
      formData.append('filename', filename);
      formData.append('include_page_breaks', String(Boolean(opcoes.includePageBreaks)));
      formData.append('include_images', String(Boolean(opcoes.includeImages)));
      formData.append('ocr_fallback', String(opcoes.ocrFallback ?? true));
      formData.append('response_format', 'json');
      return { method: 'POST', body: formData };
    },
    onStatus
  );

  if (!resposta.ok) {
    const erro = await resposta.json().catch(() => ({ detail: 'Falha na conversão para .MD.' }));
    throw new Error(erro.detail || 'Não foi possível converter o PDF para Markdown.');
  }

  return resposta.json();
}

/**
 * Solicita download direto do pacote `.zip` (`.md` + `images/`) via `POST /api/pdf/to-markdown` (RF-01).
 */
export async function baixarZipMarkdownComImagens(
  arquivo: File | Blob,
  filename: string,
  includePageBreaks = false,
  onStatus?: (mensagem: string) => void
): Promise<{ blob: Blob; downloadName: string }> {
  const nomeZip = filename.replace(/\.pdf$/i, '') + '.zip';

  const resposta = await fetchComRetryColdStart(
    `${API_URL}/api/pdf/to-markdown`,
    () => {
      const formData = new FormData();
      formData.append('file', arquivo, filename);
      formData.append('filename', filename);
      formData.append('include_page_breaks', String(includePageBreaks));
      formData.append('include_images', 'true');
      formData.append('ocr_fallback', 'true');
      formData.append('response_format', 'zip');
      return { method: 'POST', body: formData };
    },
    onStatus
  );

  if (!resposta.ok) {
    const erro = await resposta.json().catch(() => ({ detail: 'Falha ao gerar pacote ZIP.' }));
    throw new Error(erro.detail || 'Não foi possível gerar o pacote .ZIP.');
  }

  return { blob: await resposta.blob(), downloadName: nomeZip };
}

/**
 * Converte Markdown GFM em PDF formatado com tema visual via `POST /api/markdown/to-pdf` (RF-02).
 */
export async function exportarMarkdownNativoParaPdf(opcoes: {
  filename: string;
  markdown: string;
  theme: TemaMarkdownPdf;
  pageSize: 'A4' | 'Letter';
  marginMm?: number;
  headerText?: string;
  footerPageNumbers?: boolean;
  preview?: boolean;
  overlays?: OverlayItem[];
  security?: SecurityOptions;
  signal?: AbortSignal;
  onStatus?: (mensagem: string) => void;
}): Promise<{ blob: Blob; downloadName: string }> {
  const nomeSaida = opcoes.filename.replace(/\.(md|pdf)$/i, '') + '.pdf';

  if (USE_MOCK) {
    const blobSimulado = new Blob([opcoes.markdown], { type: 'text/markdown;charset=utf-8' });
    return { blob: blobSimulado, downloadName: nomeSaida };
  }

  const corpo = JSON.stringify({
    filename: nomeSaida,
    markdown: opcoes.markdown,
    theme: opcoes.theme,
    page_size: opcoes.pageSize,
    margin_mm: opcoes.marginMm ?? 20,
    header_text: opcoes.headerText || null,
    footer_page_numbers: opcoes.footerPageNumbers ?? true,
    preview: Boolean(opcoes.preview),
    overlays: opcoes.overlays ?? [],
    security: opcoes.preview ? null : opcoes.security ?? null,
  });

  const resposta = await fetchComRetryColdStart(
    `${API_URL}/api/markdown/to-pdf`,
    () => ({
      method: 'POST',
      headers: { 'Content-Type': 'application/json' },
      signal: opcoes.signal,
      body: corpo,
    }),
    opcoes.onStatus,
    opcoes.signal
  );

  if (!resposta.ok) {
    const erro = await resposta.json().catch(() => ({ detail: 'Erro ao gerar PDF.' }));
    throw new Error(erro.detail || 'Não foi possível gerar o PDF a partir do Markdown.');
  }

  return { blob: await resposta.blob(), downloadName: nomeSaida };
}

/**
 * Exporta o PDF aplicando Patching In-Place com Reflow Dinâmico, overlays (RF-06)
 * e tarjas LGPD / criptografia AES-256 (RF-08).
 */
export async function exportarMarkdownParaPdf(
  filename: string,
  markdown: string,
  assets: AssetLocal[],
  originalPdfBlob?: Blob,
  blocks?: BlocoLayout[],
  signal?: AbortSignal,
  preview = false,
  onStatus?: (mensagem: string) => void,
  overlays?: OverlayItem[],
  security?: SecurityOptions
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

    const corpoJson = JSON.stringify({
      filename: nomeSaida,
      markdown,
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
      overlays: overlays ?? [],
      security: preview ? null : security ?? null,
    });

    return fetchComRetryColdStart(
      `${API_URL}/api/pdf/export`,
      () => ({
        method: 'POST',
        headers: { 'Content-Type': 'application/json' },
        signal,
        body: corpoJson,
      }),
      onStatus,
      signal
    );
  };

  const jaEmCache = Boolean(pdfCacheKey && chavesJaEnviadasAoServidor.has(pdfCacheKey));
  let resposta = await enviarRequisicao(!jaEmCache);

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

/**
 * Reordena, gira, exclui ou mescla páginas via `POST /api/pdf/pages/transform` (RF-05).
 */
export async function transformarPaginasPdf(opcoes: {
  originalPdfBlob: Blob;
  filename: string;
  order: number[];
  rotations: Record<number, number>;
  mergeFiles?: File[];
  blocks?: BlocoLayout[];
  markdown?: string;
  onStatus?: (mensagem: string) => void;
}): Promise<PageTransformResponse> {
  const resposta = await fetchComRetryColdStart(
    `${API_URL}/api/pdf/pages/transform`,
    () => {
      const formData = new FormData();
      formData.append('file', opcoes.originalPdfBlob, opcoes.filename);
      formData.append('filename', opcoes.filename);
      formData.append('order', JSON.stringify(opcoes.order));
      formData.append('rotations', JSON.stringify(opcoes.rotations));
      if (opcoes.blocks) {
        formData.append('blocks', JSON.stringify(opcoes.blocks));
      }
      if (opcoes.markdown !== undefined) {
        formData.append('markdown', opcoes.markdown);
      }
      for (const arquivoExtra of opcoes.mergeFiles ?? []) {
        formData.append('merge_pdfs', arquivoExtra, arquivoExtra.name);
      }
      return { method: 'POST', body: formData };
    },
    opcoes.onStatus
  );

  if (!resposta.ok) {
    const erro = await resposta.json().catch(() => ({ detail: 'Falha ao transformar páginas.' }));
    throw new Error(erro.detail || 'Não foi possível reorganizar as páginas do PDF.');
  }

  const dados: PageTransformResponse = await resposta.json();
  if (dados.pdf_cache_key) {
    chavesJaEnviadasAoServidor.add(dados.pdf_cache_key);
  }
  return dados;
}

/**
 * Solicita descarte imediato do PDF da memória RAM do servidor (`DELETE /api/pdf/cache/{key}`, RF-08).
 */
export async function limparCacheServidor(originalPdfBlob: Blob): Promise<void> {
  if (USE_MOCK || originalPdfBlob.size === 0) return;

  const chave = await calcularChaveCacheBlob(originalPdfBlob);
  await fetch(`${API_URL}/api/pdf/cache/${encodeURIComponent(chave)}`, {
    method: 'DELETE',
  });
  chavesJaEnviadasAoServidor.delete(chave);
}
