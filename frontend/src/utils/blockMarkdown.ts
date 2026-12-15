import type { BlocoLayout } from '../db/database';

/**
 * Representa um bloco editável exibido no front-end sem expor comentários HTML.
 */
export interface BlocoEditavel {
  id: string;
  page: number;
  conteudo: string;
  blockType?: 'text' | 'table';
  readOnly?: boolean;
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

  // Se o documento não possui marcadores (modo Markdown nativo, mock ou legado), retorna bloco único
  if (matches.length === 0) {
    return [
      {
        id: 'livre',
        page: 1,
        conteudo: markdownComMarcadores.trim(),
        blockType: 'text',
        readOnly: false,
      },
    ];
  }

  const mapaBloco = new Map<string, BlocoLayout>();
  for (const b of blocks ?? []) {
    mapaBloco.set(b.id, b);
  }

  return matches.map((match, idx) => {
    const id = match[1];
    const inicio = (match.index ?? 0) + match[0].length;
    const fim =
      idx + 1 < matches.length
        ? (matches[idx + 1].index ?? markdownComMarcadores.length)
        : markdownComMarcadores.length;

    const trechoBruto = markdownComMarcadores.slice(inicio, fim);
    const conteudoLimpo = trechoBruto.replace(REGEX_IMAGEM_ASSET, '').trim();

    const meta = mapaBloco.get(id);
    const pageMatch = id.match(/^p(\d+)-/);
    const page = meta?.page ?? (pageMatch ? Number(pageMatch[1]) : 1);

    return {
      id,
      page,
      conteudo: conteudoLimpo,
      blockType: meta?.block_type ?? 'text',
      readOnly: Boolean(meta?.read_only),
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
