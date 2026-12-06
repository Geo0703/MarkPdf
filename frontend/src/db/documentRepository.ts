import { db, type AssetLocal, type DocumentoLocal } from './database';
import type { ParsePdfResponse } from '../services/api';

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
    pageCount: resultadoParse.page_count,
    markdown: resultadoParse.markdown,
    sections: resultadoParse.sections,
    blocks: resultadoParse.blocks ?? [],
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
 * Remove um documento do histórico e limpa todas as imagens vinculadas a ele.
 */
export async function excluirDocumento(docId: string): Promise<void> {
  await db.transaction('rw', db.documents, db.assets, async () => {
    await db.assets.where('docId').equals(docId).delete();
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
