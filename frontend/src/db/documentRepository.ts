import {
  db,
  type AssetLocal,
  type DocumentoLocal,
  type OverlayItem,
  type SnapshotLocal,
  type TemaMarkdownPdf,
} from './database';
import type { ParsePdfResponse } from '../services/api';

/** Limite máximo de snapshots mantidos por documento (RN-07.2) */
const MAX_SNAPSHOTS_POR_DOCUMENTO = 20;

/**
 * Lista todos os documentos salvos localmente, do mais recente para o mais antigo.
 */
export async function listarDocumentosRecentes(): Promise<DocumentoLocal[]> {
  return db.documents.orderBy('updatedAt').reverse().toArray();
}

/**
 * Busca um documento específico pelo ID para abrir na Tela 2 (Workspace).
 */
export async function obterDocumentoPorId(docId: string): Promise<DocumentoLocal | undefined> {
  return db.documents.get(docId);
}

/**
 * Retorna todas as imagens extraídas vinculadas a um documento.
 */
export async function listarAssetsDoDocumento(docId: string): Promise<AssetLocal[]> {
  return db.assets.where('docId').equals(docId).toArray();
}

/**
 * Atualiza o conteúdo Markdown e o timestamp de modificação no IndexedDB (auto-save).
 */
export async function atualizarMarkdownDocumento(docId: string, markdown: string): Promise<void> {
  await db.documents.update(docId, {
    markdown,
    updatedAt: Date.now(),
  });
}

/**
 * Atualiza campos arbitrários do documento (tema, tamanho de página, overlays ou PDF transformado).
 */
export async function atualizarDocumentoLocal(
  docId: string,
  alteracoes: Partial<DocumentoLocal>
): Promise<void> {
  await db.documents.update(docId, {
    ...alteracoes,
    updatedAt: Date.now(),
  });
}

/**
 * Salva um PDF recém-convertido junto com seus blocos de layout e imagens em uma transação.
 */
export async function salvarDocumentoConvertido(
  arquivoOriginal: File,
  resultadoParse: ParsePdfResponse
): Promise<DocumentoLocal> {
  const agora = Date.now();
  const id = crypto.randomUUID();

  const novoDocumento: DocumentoLocal = {
    id,
    filename: resultadoParse.filename || arquivoOriginal.name,
    extractionMode: resultadoParse.extraction_mode,
    originMode: 'pdf_patch',
    pageCount: resultadoParse.page_count,
    markdown: resultadoParse.markdown,
    sections: resultadoParse.sections,
    blocks: resultadoParse.blocks ?? [],
    overlays: [],
    originalPdfBlob: arquivoOriginal,
    createdAt: agora,
    updatedAt: agora,
  };

  const assets: AssetLocal[] = resultadoParse.assets.map((asset) => ({
    key: `${id}:${asset.id}`,
    docId: id,
    assetId: asset.id,
    mimeType: asset.mime_type,
    dataBase64: asset.data_base64,
  }));

  await db.transaction('rw', db.documents, db.assets, async () => {
    await db.documents.add(novoDocumento);
    if (assets.length > 0) {
      await db.assets.bulkAdd(assets);
    }
  });

  return novoDocumento;
}

/**
 * Cria um novo documento nativo em Markdown para conversão com temas visuais (RF-02).
 */
export async function criarDocumentoMarkdownNativo(
  filename: string,
  markdownInicial: string,
  theme: TemaMarkdownPdf = 'corporativo',
  pageSize: 'A4' | 'Letter' = 'A4'
): Promise<DocumentoLocal> {
  const agora = Date.now();
  const id = crypto.randomUUID();
  const nomePdf = filename.replace(/\.(md|markdown)$/i, '').replace(/\.pdf$/i, '') + '.pdf';

  const novoDocumento: DocumentoLocal = {
    id,
    filename: nomePdf,
    extractionMode: 'native_text',
    originMode: 'markdown_native',
    theme,
    pageSize,
    pageCount: 1,
    markdown: markdownInicial,
    sections: [],
    blocks: [],
    overlays: [],
    originalPdfBlob: new Blob([], { type: 'application/pdf' }),
    createdAt: agora,
    updatedAt: agora,
  };

  await db.documents.add(novoDocumento);
  return novoDocumento;
}

/**
 * Salva um snapshot local (automático ou marco manual) aplicando a política FIFO
 * de no máximo 20 snapshots por documento, preservando os marcos manuais (RN-07.2).
 */
export async function salvarSnapshot(
  docId: string,
  markdown: string,
  label: string,
  isManual: boolean,
  overlays?: OverlayItem[]
): Promise<SnapshotLocal> {
  const snapshot: SnapshotLocal = {
    id: crypto.randomUUID(),
    docId,
    label,
    isManual,
    markdown,
    overlays: overlays ? [...overlays] : undefined,
    createdAt: Date.now(),
  };

  await db.transaction('rw', db.snapshots, async () => {
    await db.snapshots.add(snapshot);

    const todos = await db.snapshots.where('docId').equals(docId).sortBy('createdAt');
    if (todos.length > MAX_SNAPSHOTS_POR_DOCUMENTO) {
      const excedente = todos.length - MAX_SNAPSHOTS_POR_DOCUMENTO;
      // Prioriza remover snapshots automáticos mais antigos, preservando marcos manuais
      const candidatosAuto = todos.filter((s) => !s.isManual);
      const paraRemover = candidatosAuto.slice(0, excedente).map((s) => s.id);

      // Se ainda exceder (mais de 20 manuais), remove os mais antigos restantes
      if (paraRemover.length < excedente) {
        const restantes = todos
          .filter((s) => !paraRemover.includes(s.id))
          .slice(0, excedente - paraRemover.length)
          .map((s) => s.id);
        paraRemover.push(...restantes);
      }

      if (paraRemover.length > 0) {
        await db.snapshots.bulkDelete(paraRemover);
      }
    }
  });

  return snapshot;
}

/** Lista todos os snapshots de um documento, do mais recente para o mais antigo (RF-07). */
export async function listarSnapshots(docId: string): Promise<SnapshotLocal[]> {
  const lista = await db.snapshots.where('docId').equals(docId).sortBy('createdAt');
  return lista.reverse();
}

/** Remove um snapshot individual do histórico local. */
export async function excluirSnapshot(snapshotId: string): Promise<void> {
  await db.snapshots.delete(snapshotId);
}

/**
 * Remove um documento do histórico e limpa em cascata todas as imagens (`assets`)
 * e versões (`snapshots`) vinculadas em uma única transação (RN-07.4).
 */
export async function excluirDocumento(docId: string): Promise<void> {
  await db.transaction('rw', db.documents, db.assets, db.snapshots, async () => {
    await db.assets.where('docId').equals(docId).delete();
    await db.snapshots.where('docId').equals(docId).delete();
    await db.documents.delete(docId);
  });
}

/**
 * Dispara o download de um Blob diretamente no navegador do usuário.
 */
export function baixarBlobComoArquivo(blob: Blob, nomeArquivo: string): void {
  const urlTemporaria = URL.createObjectURL(blob);
  const link = document.createElement('a');
  link.href = urlTemporaria;
  link.download = nomeArquivo;
  document.body.appendChild(link);
  link.click();
  document.body.removeChild(link);
  URL.revokeObjectURL(urlTemporaria);
}
