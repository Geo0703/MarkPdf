import { useEffect, useState } from 'react';
import { Download, Loader2 } from 'lucide-react';
import { WorkspaceBar } from '../../components/WorkspaceBar/WorkspaceBar';
import { MarkdownEditor } from '../../components/MarkdownEditor/MarkdownEditor';
import { PdfPreview } from '../../components/PdfPreview/PdfPreview';
import type { AssetLocal, DocumentoLocal } from '../../db/database';
import {
  atualizarMarkdownDocumento,
  baixarBlobComoArquivo,
  listarAssetsDoDocumento,
  obterDocumentoPorId,
} from '../../db/documentRepository';
import { converterPdfParaMarkdown, exportarMarkdownParaPdf } from '../../services/api';
import './EditorWorkspace.css';

interface EditorWorkspaceProps {
  /** ID do documento aberto no IndexedDB */
  docId: string;
  /** Callback para retornar à Tela 1 (Upload e Recentes) */
  onVoltar: () => void;
}

/**
 * Tela 2 do MarkPDF: editor Markdown em tempo real + preview A4 + download do PDF.
 */
export function EditorWorkspace({ docId, onVoltar }: EditorWorkspaceProps) {
  const [documento, setDocumento] = useState<DocumentoLocal | null>(null);
  const [assets, setAssets] = useState<AssetLocal[]>([]);
  const [markdown, setMarkdown] = useState('');
  const [salvando, setSalvando] = useState(false);
  const [exportando, setExportando] = useState(false);
  const [processandoOcr, setProcessandoOcr] = useState(false);
  const [abaMobile, setAbaMobile] = useState<'editor' | 'preview'>('editor');

  /** Carrega documento e imagens do IndexedDB ao abrir o workspace */
  useEffect(() => {
    Promise.all([obterDocumentoPorId(docId), listarAssetsDoDocumento(docId)]).then(
      ([doc, listaAssets]) => {
        if (!doc) {
          onVoltar();
          return;
        }
        setDocumento(doc);
        setMarkdown(doc.markdown);
        setAssets(listaAssets);
      }
    );
  }, [docId, onVoltar]);

  /** Auto-save com debounce de 300 ms para não sobrecarregar o IndexedDB */
  useEffect(() => {
    if (!documento || markdown === documento.markdown) return;

    setSalvando(true);
    const timer = setTimeout(async () => {
      await atualizarMarkdownDocumento(documento.id, markdown);
      setDocumento((anterior) => (anterior ? { ...anterior, markdown } : anterior));
      setSalvando(false);
    }, 300);

    return () => clearTimeout(timer);
  }, [markdown, documento]);

  /** Força reprocessamento por OCR usando o Blob do PDF original salvo localmente */
  const handleReprocessarOcr = async () => {
    if (!documento) return;
    setProcessandoOcr(true);
    try {
      const arquivo = new File([documento.originalPdfBlob], documento.filename, {
        type: 'application/pdf',
      });
      const resultado = await converterPdfParaMarkdown(arquivo, 'force');
      setMarkdown(resultado.markdown);
    } finally {
      setProcessandoOcr(false);
    }
  };

  /** Exporta o Markdown atual + imagens para PDF e inicia o download */
  const handleDownloadPdf = async () => {
    if (!documento) return;
    setExportando(true);
    try {
      const { blob, downloadName } = await exportarMarkdownParaPdf(
        documento.filename,
        markdown,
        assets
      );
      baixarBlobComoArquivo(blob, downloadName);
    } finally {
      setExportando(false);
    }
  };

  if (!documento) {
    return null;
  }

  return (
    <div className="workspace">
      <WorkspaceBar
        filename={documento.filename}
        salvando={salvando}
        processandoOcr={processandoOcr}
        onVoltar={onVoltar}
        onReprocessarOcr={handleReprocessarOcr}
      />

      <div className="workspace__abas-mobile" role="tablist">
        <button
          type="button"
          role="tab"
          aria-selected={abaMobile === 'editor'}
          className={`workspace__aba ${abaMobile === 'editor' ? 'workspace__aba--ativa' : ''}`}
          onClick={() => setAbaMobile('editor')}
        >
          Editor .MD
        </button>
        <button
          type="button"
          role="tab"
          aria-selected={abaMobile === 'preview'}
          className={`workspace__aba ${abaMobile === 'preview' ? 'workspace__aba--ativa' : ''}`}
          onClick={() => setAbaMobile('preview')}
        >
          Preview .PDF
        </button>
      </div>

      <main className="workspace__paineis">
       <div className={`workspace__painel ${abaMobile === 'preview' ? 'workspace__painel--oculto-mobile' : ''}`}> 
          <MarkdownEditor valor={markdown} onChange={setMarkdown} />
        </div>

       <div className={`workspace__painel ${abaMobile === 'editor' ? 'workspace__painel--oculto-mobile' : ''}`}> 
          <PdfPreview markdown={markdown} assets={assets} />
        </div>
      </main>

      <footer className="workspace__rodape">
        <button
          type="button"
          className="workspace__download"
          onClick={handleDownloadPdf}
          disabled={exportando}
        >
          {exportando ? <Loader2 size={18} /> : <Download size={18} />}
          <span>{exportando ? 'GERANDO PDF...' : 'DOWNLOAD PDF'}</span>
        </button>
      </footer>
    </div>
  );
}
