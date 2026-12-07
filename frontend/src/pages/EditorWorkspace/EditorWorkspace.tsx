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
 * - Direita: visor em <canvas> do PDF real atualizado automaticamente em segundo plano.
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

  // Referências para controlar debounce independente de auto-save e preview sem conflito
  const carregadoInicialRef = useRef(false);
  const ultimoMarkdownSalvoRef = useRef('');
  const ultimoMarkdownRenderizadoRef = useRef('');
  const abortControllerRef = useRef<AbortController | null>(null);
  const versaoRenderRef = useRef(0);

  /** Solicita ao back-end o PDF atualizado em segundo plano, cancelando requisições antigas */
  const renderizarPdfAtualizado = useCallback(
    async (
      docAtual: DocumentoLocal,
      markdownSerializado: string,
      listaAssets: AssetLocal[]
    ) => {
      // Cancela qualquer exportação anterior ainda em andamento para evitar race condition
      abortControllerRef.current?.abort();
      const controller = new AbortController();
      abortControllerRef.current = controller;

      const versaoAtual = ++versaoRenderRef.current;
      setAtualizandoPdf(true);

      try {
        const { blob } = await exportarMarkdownParaPdf(
          docAtual.filename,
          markdownSerializado,
          listaAssets,
          docAtual.originalPdfBlob,
          docAtual.blocks,
          controller.signal
        );

        // Só aplica o resultado se esta ainda for a renderização mais recente
        if (versaoAtual === versaoRenderRef.current && blob.type === 'application/pdf') {
          ultimoMarkdownRenderizadoRef.current = markdownSerializado;
          setPdfRenderizado(blob);
        }
      } catch (erro) {
        // Ignora cancelamentos intencionais e mantém o último PDF visível em caso de instabilidade
        if (erro instanceof DOMException && erro.name === 'AbortError') {
          return;
        }
      } finally {
        if (versaoAtual === versaoRenderRef.current) {
          setAtualizandoPdf(false);
        }
      }
    },
    []
  );

  /** Carrega documento, blocos limpos e o PDF inicial no visor */
  useEffect(() => {
    carregadoInicialRef.current = false;
    abortControllerRef.current?.abort();

    Promise.all([obterDocumentoPorId(docId), listarAssetsDoDocumento(docId)]).then(
      ([doc, listaAssets]) => {
        if (!doc) {
          onVoltar();
          return;
        }
        const blocosIniciais = extrairBlocosLimpos(doc.markdown, doc.blocks);
        const markdownInicial = serializarBlocosParaApi(blocosIniciais);

        setDocumento(doc);
        setAssets(listaAssets);
        setBlocos(blocosIniciais);
        setPdfRenderizado(doc.originalPdfBlob);

        ultimoMarkdownSalvoRef.current = markdownInicial;
        ultimoMarkdownRenderizadoRef.current = markdownInicial;
        carregadoInicialRef.current = true;

        // Se o documento reaberto já possui edições salvas em relação aos blocos originais,
        // sincroniza o PDF em segundo plano automaticamente sem bloquear a tela.
        const possuiEdicoesSalvas =
          Boolean(doc.blocks?.length) &&
          blocosIniciais.some((b) => {
            const blocoOrig = doc.blocks?.find((orig) => orig.id === b.id);
            return blocoOrig && b.conteudo.trim() !== blocoOrig.original_markdown.trim();
          });

        if (possuiEdicoesSalvas) {
          renderizarPdfAtualizado(doc, markdownInicial, listaAssets);
        }
      }
    );

    return () => {
      abortControllerRef.current?.abort();
    };
  }, [docId, onVoltar, renderizarPdfAtualizado]);

  /** Atualiza o conteúdo de um único bloco editável na interface */
  const handleAlterarBloco = (blocoId: string, novoConteudo: string) => {
    setBlocos((listaAtual) =>
      listaAtual.map((b) => (b.id === blocoId ? { ...b, conteudo: novoConteudo } : b))
    );
  };

  /**
   * Auto-save no IndexedDB (300 ms) — isolado do preview para nunca cancelar o timer do PDF.
   */
  useEffect(() => {
    if (!documento || !carregadoInicialRef.current) return;

    const markdownSerializado = serializarBlocosParaApi(blocos);
    if (markdownSerializado === ultimoMarkdownSalvoRef.current) return;

    setSalvando(true);
    const timerSave = setTimeout(async () => {
      await atualizarMarkdownDocumento(documento.id, markdownSerializado);
      ultimoMarkdownSalvoRef.current = markdownSerializado;
      setSalvando(false);
    }, 300);

    return () => {
      clearTimeout(timerSave);
    };
  }, [blocos, documento]);

  /**
   * Atualização automática e transparente do PDF em tempo real (500 ms após pausa na digitação).
   */
  useEffect(() => {
    if (!documento || !carregadoInicialRef.current) return;

    const markdownSerializado = serializarBlocosParaApi(blocos);
    if (markdownSerializado === ultimoMarkdownRenderizadoRef.current) return;

    const timerPreview = setTimeout(() => {
      renderizarPdfAtualizado(documento, markdownSerializado, assets);
    }, 500);

    return () => {
      clearTimeout(timerPreview);
    };
  }, [blocos, documento, assets, renderizarPdfAtualizado]);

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

  /** Baixa o PDF atualizado (reutiliza o Blob já renderizado se estiver sincronizado) */
  const handleDownloadPdf = async () => {
    if (!documento) return;
    const markdownSerializado = serializarBlocosParaApi(blocos);
    const nomeSaida = documento.filename.replace(/\.pdf$/i, '') + '-editado.pdf';

    // Se o preview já está 100% atualizado com o último texto editado, faz download imediato
    if (
      pdfRenderizado &&
      pdfRenderizado.type === 'application/pdf' &&
      markdownSerializado === ultimoMarkdownRenderizadoRef.current &&
      !atualizandoPdf
    ) {
      baixarBlobComoArquivo(pdfRenderizado, nomeSaida);
      return;
    }

    setExportando(true);
    try {
      const { blob, downloadName } = await exportarMarkdownParaPdf(
        documento.filename,
        markdownSerializado,
        assets,
        documento.originalPdfBlob,
        documento.blocks
      );
      if (blob.type === 'application/pdf') {
        ultimoMarkdownRenderizadoRef.current = markdownSerializado;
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
          <PdfPreview pdfBlob={pdfRenderizado} atualizando={atualizandoPdf} />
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
