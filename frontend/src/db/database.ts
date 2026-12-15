import Dexie, { type Table } from 'dexie';

/** Temas visuais disponíveis para conversão Markdown → PDF (RF-02). */
export type TemaMarkdownPdf =
  | 'corporativo'
  | 'academico'
  | 'curriculo'
  | 'tecnico'
  | 'minimalista';

/**
 * Representa uma seção estruturada do documento Markdown (Skill IA / MCP).
 */
export interface SecaoDocumento {
  id: string;
  title: string;
  level: number;
  startLine: number;
  endLine: number;
  preview?: string;
  char_count?: number;
  content_hash?: string;
  page?: number | null;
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
  block_type?: 'text' | 'table';
  read_only?: boolean;
}

/**
 * Overlay de imagem ou assinatura posicionado sobre o PDF em coordenadas percentuais (RF-06).
 */
export interface OverlayItem {
  id: string;
  page: number;
  type: 'image' | 'signature';
  x_pct: number;
  y_pct: number;
  width_pct: number;
  height_pct: number;
  data_base64: string;
  mime_type: 'image/png' | 'image/jpeg';
}

/**
 * Registro principal de um documento editado e salvo no IndexedDB do usuário.
 * Suporta tanto PDFs com Patching In-Place (`pdf_patch`) quanto documentos
 * criados diretamente em Markdown (`markdown_native`, RF-02).
 */
export interface DocumentoLocal {
  id: string;
  filename: string;
  extractionMode: 'native_text' | 'ocr' | 'hybrid';
  originMode?: 'pdf_patch' | 'markdown_native';
  theme?: TemaMarkdownPdf;
  pageSize?: 'A4' | 'Letter';
  pageCount: number;
  markdown: string;
  sections: SecaoDocumento[];
  blocks?: BlocoLayout[];
  overlays?: OverlayItem[];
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
 * Snapshot de versão salvo localmente no IndexedDB para histórico e reversão segura (RF-07).
 */
export interface SnapshotLocal {
  id: string;
  docId: string;
  label: string;
  isManual: boolean;
  markdown: string;
  overlays?: OverlayItem[];
  createdAt: number;
}

/**
 * Instância do banco local IndexedDB gerenciada via Dexie.
 */
class MarkPdfDatabase extends Dexie {
  documents!: Table<DocumentoLocal, string>;
  assets!: Table<AssetLocal, string>;
  snapshots!: Table<SnapshotLocal, string>;

  constructor() {
    super('MarkPdfDB');

    this.version(1).stores({
      documents: 'id, filename, updatedAt',
      assets: 'key, docId',
    });

    // v2: adiciona tabela local de snapshots para histórico de versões (RF-07)
    this.version(2).stores({
      documents: 'id, filename, updatedAt',
      assets: 'key, docId',
      snapshots: 'id, docId, createdAt',
    });
  }
}

export const db = new MarkPdfDatabase();
