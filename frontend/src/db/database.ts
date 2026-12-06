import Dexie, { type Table } from 'dexie';

/**
 * Representa uma seção estruturada do documento Markdown (Fase 2 — Skill IA).
 */
export interface SecaoDocumento {
  id: string;
  title: string;
  level: number;
  startLine: number;
  endLine: number;
}

/**
 * Metadados espaciais e tipográficos de um bloco no PDF original
 * usados para aplicar Patching In-Place 100% fiel na exportação.
 */
export interface BlocoLayout {
  id: string;
  page: number;
  bbox: number[];
  font_size: number;
  font_family: 'serif' | 'sans-serif' | 'monospace';
  color: string;
  align: 'left' | 'center' | 'right' | 'justify';
  original_markdown: string;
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
  blocks?: BlocoLayout[];
  originalPdfBlob: Blob;
  createdAt: number;
  updatedAt: number;
}

/**
 * Imagem extraída do PDF e referenciada no Markdown via `asset://img-N`.
 */
export interface AssetLocal {
  key: string;
  docId: string;
  assetId: string;
  mimeType: string;
  dataBase64: string;
}

/**
 * Instância do banco local IndexedDB gerenciada via Dexie.
 */
class MarkPdfDatabase extends Dexie {
  documents!: Table<DocumentoLocal, string>;
  assets!: Table<AssetLocal, string>;

  constructor() {
    super('MarkPdfDB');

    this.version(1).stores({
      documents: 'id, filename, updatedAt',
      assets: 'key, docId',
    });
  }
}

export const db = new MarkPdfDatabase();
