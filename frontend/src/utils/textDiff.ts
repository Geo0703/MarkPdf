import type { BlocoLayout } from '../db/database';
import type { BlocoEditavel } from './blockMarkdown';

/** Segmento atômico de diff por palavras (RF-07 — 100% client-side). */
export interface SegmentoDiff {
  tipo: 'igual' | 'adicionado' | 'removido';
  texto: string;
}

/** Resultado da comparação de um bloco editável contra o PDF original. */
export interface DiffBloco {
  blocoId: string;
  page: number;
  original: string;
  atual: string;
  segmentos: SegmentoDiff[];
}

const REGEX_TARJA_LGPD = /\|\|(.+?)\|\|/gs;

/** Normaliza quebras de linha e espaços nas pontas para comparação fiel. */
function normalizarTexto(texto: string): string {
  return texto
    .trim()
    .split('\n')
    .map((linha) => linha.trimEnd())
    .join('\n');
}

/**
 * Calcula diff por tokens (palavras + espaços) via programação dinâmica (LCS),
 * destacando exatamente o que foi adicionado ou removido sem depender de back-end (RN-07.1).
 */
export function calcularDiffPalavras(original: string, atual: string): SegmentoDiff[] {
  const tokensA = original.split(/(\s+)/).filter((t) => t.length > 0);
  const tokensB = atual.split(/(\s+)/).filter((t) => t.length > 0);

  // Proteção de desempenho para blocos gigantes (> 600 tokens): fallback por linha
  if (tokensA.length * tokensB.length > 360000) {
    if (original === atual) return [{ tipo: 'igual', texto: atual }];
    const segmentosFallback: SegmentoDiff[] = [];
    if (original) segmentosFallback.push({ tipo: 'removido', texto: original });
    if (atual) segmentosFallback.push({ tipo: 'adicionado', texto: atual });
    return segmentosFallback;
  }

  const m = tokensA.length;
  const n = tokensB.length;
  const dp: number[][] = Array.from({ length: m + 1 }, () => new Array<number>(n + 1).fill(0));

  for (let i = m - 1; i >= 0; i -= 1) {
    for (let j = n - 1; j >= 0; j -= 1) {
      if (tokensA[i] === tokensB[j]) {
        dp[i][j] = dp[i + 1][j + 1] + 1;
      } else {
        dp[i][j] = Math.max(dp[i + 1][j], dp[i][j + 1]);
      }
    }
  }

  const brutos: SegmentoDiff[] = [];
  let i = 0;
  let j = 0;

  while (i < m && j < n) {
    if (tokensA[i] === tokensB[j]) {
      brutos.push({ tipo: 'igual', texto: tokensA[i] });
      i += 1;
      j += 1;
    } else if (dp[i + 1][j] >= dp[i][j + 1]) {
      brutos.push({ tipo: 'removido', texto: tokensA[i] });
      i += 1;
    } else {
      brutos.push({ tipo: 'adicionado', texto: tokensB[j] });
      j += 1;
    }
  }

  while (i < m) {
    brutos.push({ tipo: 'removido', texto: tokensA[i] });
    i += 1;
  }
  while (j < n) {
    brutos.push({ tipo: 'adicionado', texto: tokensB[j] });
    j += 1;
  }

  // Agrupa segmentos adjacentes do mesmo tipo para renderização limpa na UI
  const mesclados: SegmentoDiff[] = [];
  for (const seg of brutos) {
    const ultimo = mesclados[mesclados.length - 1];
    if (ultimo && ultimo.tipo === seg.tipo) {
      ultimo.texto += seg.texto;
    } else {
      mesclados.push({ ...seg });
    }
  }

  return mesclados;
}

/**
 * Compara a lista de blocos atuais contra os `original_markdown` do PDF original,
 * devolvendo apenas os blocos que sofreram alterações reais (RF-07).
 */
export function calcularDiffBlocos(
  blocosOriginais: BlocoLayout[] | undefined,
  blocosAtuais: BlocoEditavel[]
): DiffBloco[] {
  if (!blocosOriginais || blocosOriginais.length === 0) {
    return [];
  }

  const mapaOriginal = new Map<string, BlocoLayout>();
  for (const b of blocosOriginais) {
    mapaOriginal.set(b.id, b);
  }

  const diffs: DiffBloco[] = [];
  for (const atual of blocosAtuais) {
    const orig = mapaOriginal.get(atual.id);
    if (!orig) continue;

    const textoOrig = normalizarTexto(orig.original_markdown);
    const textoAtual = normalizarTexto(atual.conteudo);
    if (textoOrig === textoAtual) continue;

    diffs.push({
      blocoId: atual.id,
      page: atual.page,
      original: orig.original_markdown,
      atual: atual.conteudo,
      segmentos: calcularDiffPalavras(textoOrig, textoAtual),
    });
  }

  return diffs;
}

/**
 * Conta quantos trechos marcados com tarja definitiva LGPD (`||dado sensível||`)
 * existem no Markdown atual para exibir confirmação antes do download (RN-08.4).
 */
export function contarTarjasLgpd(markdown: string): number {
  const matches = markdown.match(REGEX_TARJA_LGPD);
  return matches ? matches.length : 0;
}
