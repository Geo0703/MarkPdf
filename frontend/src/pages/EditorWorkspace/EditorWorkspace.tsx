import { useCallback, useEffect, useRef, useState } from 'react';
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
import {
  extrairBlocosLimpos,
  serializarBlocosParaApi,
  type BlocoEditavel,
} from '../../utils/blockMarkdown';
import './EditorWorkspace.css';

interface EditorWorkspaceProps {
  /** ID do documento aberto no IndexedDB */
  docId: string;
  /** Callback para retornar à Tela 1 (Upload e Recentes) */
  onVoltar: () => void;
}

/**
 * Tela 2 do MarkPDF:
 * - Esquerda: edição limpa por blocos (sem exibir <!-- block:... -->).
 * - Direita: visor do próprio PDF já renderizado com as alterações via Patching In-Place.
 */
export function EditorWorkspace({ docId, onVoltar }: EditorWorkspaceProps) {
  const [documento, setDocumento] = useState<DocumentoLocal | null>(null);
  const [assets, setAssets] = useState<AssetLocal[]>([]);
  const [blocos, setBlocos] = useState<BlocoEditavel[]>([]);
  const [pdfRenderizado, setPdfRenderizado] = useState<Blob | null>(null);
  const [salvando, setSalvando] = useState(false);
  const [atualizandoPdf, setAtualizandoPdf] = useState(false);
  const [exportando, setExportando] = useState(false);
  const [processandoOcr, setProcessandoOcr] = useState(false);
  const [abaMobile, setAbaMobile] = useState<'editor' | 'preview'>('editor');

  // Evita re-renderizar o PDF imediatamente ao abrir o documento antes de qualquer edição
  const carregadoInicialRef = useRef(false);

  /** Carrega documento, blocos limpos e o PDF original no visor */
  useEffect(() => {
    carregadoInicialRef.current = false;

    Promise.all([obterDocumentoPorId(docId), listarAssetsDoDocumento(docId)]).then(
      ([doc, listaAssets]) => {
        if (!doc) {
          onVoltar();
          return;
        }
        setDocumento(doc);
        setAssets(listaAssets);
        setBlocos(extrairBlocosLimpos(doc.markdown, doc.blocks));
        setPdfRenderizado(doc.originalPdfBlob);
        carregadoInicialRef.current = true;
      }
    );
  }, [docId, onVoltar]);

  /** Solicita ao back-end o PDF atualizado com Patching In-Place para exibir no visor */
  const renderizarPdfAtualizado = useCallback(
    async (docAtual: DocumentoLocal, blocosAtuais: BlocoEditavel[]) => {
      setAtualizandoPdf(true);
      try {
        const markdownSerializado = serializarBlocosParaApi(blocosAtuais);
        const { blob } = await exportarMarkdownParaPdf(
          docAtual.filename,
          markdownSerializado,
          assets,
          docAtual.originalPdfBlob,
          docAtual.blocks
        );
        // Só atualiza o visor se a resposta for um PDF válido (no modo mock retorna .md)
        if (blob.type === 'application/pdf') {
          setPdfRenderizado(blob);
        }
      } catch {
        // Mantém o último PDF renderizado visível em caso de instabilidade de rede
      } finally {
        setAtualizandoPdf(false);
      }
    },
    [assets]
  );

  /** Atualiza o conteúdo de um único bloco editável na interface */
  const handleAlterarBloco = (blocoId: string, novoConteudo: string) => {
    setBlocos((listaAtual) =>
      listaAtual.map((b) => (b.id === blocoId ? { ...b, conteudo: novoConteudo } : b))
    );
  };

  /**
   * Auto-save no IndexedDB (300 ms) + re-renderização automática do PDF real (900 ms)
   * sempre que o usuário edita qualquer bloco.
   */
  useEffect(() => {
    if (!documento || !carregadoInicialRef.current) return;

    const markdownSerializado = serializarBlocosParaApi(blocos);
    if (markdownSerializado === documento.markdown) return;

    setSalvando(true);
    const timerSave = setTimeout(async () => {
      await atualizarMarkdownDocumento(documento.id, markdownSerializado);
      setDocumento((anterior) =>
        anterior ? { ...anterior, markdown: markdownSerializado } : anterior
      );
      setSalvando(false);
    }, 300);

    const timerPreview = setTimeout(() => {
      renderizarPdfAtualizado(documento, blocos);
    }, 900);

    return () => {
      clearTimeout(timerSave);
      clearTimeout(timerPreview);
    };
  }, [blocos, documento, renderizarPdfAtualizado]);

  const handleReprocessarOcr = async () => {
    if (!documento) return;
    setProcessandoOcr(true);
    try {
      const arquivo = new File([documento.originalPdfBlob], documento.filename, {
        type: 'application/pdf',
      });
      const resultado = await converterPdfParaMarkdown(arquivo, 'force');
      setBlocos(extrairBlocosLimpos(resultado.markdown, resultado.blocks));
    } finally {
      setProcessandoOcr(false);
    }
  };

  /** Baixa o PDF já renderizado (ou gera sob demanda se ainda não foi atualizado) */
  const handleDownloadPdf = async () => {
    if (!documento) return;
    setExportando(true);
    try {
      const markdownSerializado = serializarBlocosParaApi(blocos);
      const { blob, downloadName } = await exportarMarkdownParaPdf(
        documento.filename,
        markdownSerializado,
        assets,
        documento.originalPdfBlob,
        documento.blocks
      );
      if (blob.type === 'application/pdf') {
        setPdfRenderizado(blob);
      }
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
        <div
          className={`workspace__painel ${
            abaMobile === 'preview' ? 'workspace__painel--oculto-mobile' : ''
          }`}
        >
          <MarkdownEditor blocos={blocos} onAlterarBloco={handleAlterarBloco} />
        </div>

        <div
          className={`workspace__painel ${
            abaMobile === 'editor' ? 'workspace__painel--oculto-mobile' : ''
          }`}
        >
          <PdfPreview
            pdfBlob={pdfRenderizado}
            atualizando={atualizandoPdf}
            onAtualizarAgora={() => renderizarPdfAtualizado(documento, blocos)}
          />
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
