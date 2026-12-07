import type { BlocoLayout } from '../db/database';

/**
 * Representa um bloco editável exibido no front-end sem expor comentários HTML.
 */
export interface BlocoEditavel {
  id: string;
  page: number;
  conteudo: string;
}

const REGEX_MARCADOR = /<!--\s*block:([a-zA-Z0-9_-]+)\s*-->/g;
const REGEX_IMAGEM_ASSET = /!\[[^\]]*\]\(asset:\/\/[^)]+\)/g;

/**
 * Converte o Markdown com marcadores internos (`<!-- block:p1-b1 -->`)
 * em uma lista limpa de blocos editáveis para a interface do usuário.
 */
export function extrairBlocosLimpos(
  markdownComMarcadores: string,
  blocks?: BlocoLayout[]
): BlocoEditavel[] {
  const matches = Array.from(markdownComMarcadores.matchAll(REGEX_MARCADOR));

  // Se o documento não possui marcadores (modo mock ou registro legado), retorna bloco único limpo
  if (matches.length === 0) {
    return [
      {
        id: 'livre',
        page: 1,
        conteudo: markdownComMarcadores.trim(),
      },
    ];
  }

  const mapaPagina = new Map<string, number>();
  for (const b of blocks ?? []) {
    mapaPagina.set(b.id, b.page);
  }

  return matches.map((match, idx) => {
    const id = match[1];
    const inicio = (match.index ?? 0) + match[0].length;
    const fim = idx + 1 < matches.length ? (matches[idx + 1].index ?? markdownComMarcadores.length) : markdownComMarcadores.length;

    const trechoBruto = markdownComMarcadores.slice(inicio, fim);
    // Remove marcadores de imagem da edição textual pois as imagens reais já estão no PDF
    const conteudoLimpo = trechoBruto.replace(REGEX_IMAGEM_ASSET, '').trim();

    // Descobre o número da página pelo mapa de blocos ou pelo prefixo p{N}-b{M}
    const pageMatch = id.match(/^p(\d+)-/);
    const page = mapaPagina.get(id) ?? (pageMatch ? Number(pageMatch[1]) : 1);

    return {
      id,
      page,
      conteudo: conteudoLimpo,
    };
  });
}

/**
 * Reconstrói o Markdown com marcadores internos invisíveis para enviar ao back-end
 * no formato exato esperado pelo Patching In-Place.
 */
export function serializarBlocosParaApi(blocos: BlocoEditavel[]): string {
  if (blocos.length === 1 && blocos[0].id === 'livre') {
    return blocos[0].conteudo;
  }

  return blocos
    .map((bloco) => `<!-- block:${bloco.id} -->\n${bloco.conteudo}`)
    .join('\n\n');
}

/**
 * Gera texto limpo sem nenhum marcador interno (para o botão "Copiar Markdown").
 */
export function gerarMarkdownLimpoParaCopia(blocos: BlocoEditavel[]): string {
  return blocos
    .map((b) => b.conteudo)
    .filter(Boolean)
    .join('\n\n');
}
