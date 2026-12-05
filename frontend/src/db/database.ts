import Dexie, { type Table } from 'dexie';

/**
 * Representa uma seção estruturada do documento Markdown.
 * Já nasce preparada para a Fase 2 (Skill de IA ler/editar por seção).
 */
export interface SecaoDocumento {
  id: string;
  title: string;
  level: number;
  startLine: number;
  endLine: number;
}

/**
 * Registro principal de um PDF editado e salvo no IndexedDB do usuário.
 */
export interface DocumentoLocal {
  id: string;
  filename: string;
  extractionMode: 'native_text' | 'ocr' | 'hybrid';
  pageCount: number;
  markdown: string;
  sections: SecaoDocumento[];
  originalPdfBlob: Blob;
  createdAt: number;
  updatedAt: number;
}

/**
 * Imagem extraída do PDF e referenciada no Markdown via `asset://img-N`.
 */
export interface AssetLocal {
  key: string; // Chave composta: `${docId}:${assetId}`
  docId: string;
  assetId: string;
  mimeType: string;
  dataBase64: string;
}

/**
 * Instância do banco local IndexedDB gerenciada via Dexie.
 * Substitui o localStorage para suportar arquivos PDF e imagens sem estourar 5 MB.
 */
class MarkPdfDatabase extends Dexie {
  documents!: Table<DocumentoLocal, string>;
  assets!: Table<AssetLocal, string>;

  constructor() {
    super('MarkPdfDB');

    this.version(1).stores({
      // Índices usados para ordenação por data de atualização e busca por nome
      documents: 'id, filename, updatedAt',
      // Índice por docId permite excluir todos os assets ao remover um documento
      assets: 'key, docId',
    });
  }
}

export const db = new MarkPdfDatabase();
