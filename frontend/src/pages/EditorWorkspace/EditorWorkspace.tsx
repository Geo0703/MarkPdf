import { useCallback, useEffect, useMemo, useRef, useState } from 'react';
import { Download, Loader2 } from 'lucide-react';
import { WorkspaceBar } from '../../components/WorkspaceBar/WorkspaceBar';
import { MarkdownEditor } from '../../components/MarkdownEditor/MarkdownEditor';
import { PdfPreview } from '../../components/PdfPreview/PdfPreview';
import { MdExportModal } from '../../components/MdExportModal/MdExportModal';
import { DiffViewer } from '../../components/DiffViewer/DiffViewer';
import { VersionHistory } from '../../components/VersionHistory/VersionHistory';
import { SignaturePadModal } from '../../components/SignaturePadModal/SignaturePadModal';
import { DownloadSecurityModal } from '../../components/DownloadSecurityModal/DownloadSecurityModal';
import type {
  AssetLocal,
  DocumentoLocal,
  OverlayItem,
  SnapshotLocal,
  TemaMarkdownPdf,
} from '../../db/database';
import {
  atualizarDocumentoLocal,
  atualizarMarkdownDocumento,
  baixarBlobComoArquivo,
  excluirSnapshot,
  listarAssetsDoDocumento,
  listarSnapshots,
  obterDocumentoPorId,
  salvarSnapshot,
} from '../../db/documentRepository';
import {
  baixarZipMarkdownComImagens,
  converterPdfParaMarkdown,
  converterPdfParaMarkdownAvancado,
  exportarMarkdownNativoParaPdf,
  exportarMarkdownParaPdf,
  limparCacheServidor,
  transformarPaginasPdf,
  type PdfToMarkdownResponse,
  type SecurityOptions,
} from '../../services/api';
import {
  extrairBlocosLimpos,
  gerarMarkdownLimpoParaCopia,
  serializarBlocosParaApi,
  type BlocoEditavel,
} from '../../utils/blockMarkdown';
import { calcularDiffBlocos, contarTarjasLgpd } from '../../utils/textDiff';
import './EditorWorkspace.css';

interface EditorWorkspaceProps {
  /** ID do documento aberto no IndexedDB */
  docId: string;
  /** Callback para retornar à Tela 1 (Upload e Recentes) */
  onVoltar: () => void;
}

const INTERVALO_AUTO_SNAPSHOT_MS = 5 * 60 * 1000; // 5 minutos (RN-07.2)

/** Converte Base64 de PDF em Blob nativo para atualizar o IndexedDB após RF-05 */
function base64ParaPdfBlob(base64: string): Blob {
  const binario = atob(base64);
  const bytes = new Uint8Array(binario.length);
  for (let i = 0; i < binario.length; i += 1) {
    bytes[i] = binario.charCodeAt(i);
  }
  return new Blob([bytes], { type: 'application/pdf' });
}

/**
 * Tela 2 do MarkPDF (v2.0 — exceto Copiloto IA Inline):
 * - Suporta modo Patching In-Place (`pdf_patch`) e Markdown → PDF com 5 temas (`markdown_native`, RF-02).
 * - Integra exportação avançada `.MD`/`.ZIP` (RF-01), gestão de páginas (RF-05),
 *   tabelas GFM + assinaturas/imagens (RF-06), Diff Visual + Snapshots locais (RF-07),
 *   e privacidade ativa com tarja LGPD + AES-256 + limpeza de cache no servidor (RF-08).
 */
export function EditorWorkspace({ docId, onVoltar }: EditorWorkspaceProps) {
  const [documento, setDocumento] = useState<DocumentoLocal | null>(null);
  const [assets, setAssets] = useState<AssetLocal[]>([]);
  const [blocos, setBlocos] = useState<BlocoEditavel[]>([]);
  const [overlays, setOverlays] = useState<OverlayItem[]>([]);
  const [snapshots, setSnapshots] = useState<SnapshotLocal[]>([]);
  const [pdfRenderizado, setPdfRenderizado] = useState<Blob | null>(null);
  const [totalPaginasVisor, setTotalPaginasVisor] = useState<number>(1);

  const [salvando, setSalvando] = useState(false);
  const [atualizandoPdf, setAtualizandoPdf] = useState(false);
  const [exportando, setExportando] = useState(false);
  const [processandoOcr, setProcessandoOcr] = useState(false);
  const [transformandoPaginas, setTransformandoPaginas] = useState(false);
  const [gerandoZip, setGerandoZip] = useState(false);
  const [statusServidor, setStatusServidor] = useState<string | null>(null);
  const [abaMobile, setAbaMobile] = useState<'editor' | 'preview'>('editor');

  // Estados dos modais e painéis v2.0
  const [resultadoMdModal, setResultadoMdModal] = useState<PdfToMarkdownResponse | null>(null);
  const [mostrarDiff, setMostrarDiff] = useState(false);
  const [mostrarHistorico, setMostrarHistorico] = useState(false);
  const [mostrarAssinatura, setMostrarAssinatura] = useState(false);
  const [mostrarModalDownload, setMostrarModalDownload] = useState(false);

  const carregadoInicialRef = useRef(false);
  const ultimoMarkdownSalvoRef = useRef('');
  const ultimoMarkdownSnapshotRef = useRef('');
  const ultimaChaveRenderRef = useRef('');
  const abortControllerRef = useRef<AbortController | null>(null);
  const versaoRenderRef = useRef(0);

  /** Calcula diff visual client-side contra os blocos originais (RF-07) */
  const diffsAtuais = useMemo(
    () => calcularDiffBlocos(documento?.blocks, blocos),
    [documento?.blocks, blocos]
  );

  /** Conta tarjas definitivas LGPD `||...||` no documento atual (RF-08) */
  const totalTarjasLgpd = useMemo(
    () => contarTarjasLgpd(serializarBlocosParaApi(blocos)),
    [blocos]
  );

  /** Solicita ao back-end o PDF rápido (`preview=true`) em segundo plano */
  const renderizarPdfAtualizado = useCallback(
    async (
      docAtual: DocumentoLocal,
      markdownSerializado: string,
      listaAssets: AssetLocal[],
      listaOverlays: OverlayItem[]
    ) => {
      abortControllerRef.current?.abort();
      const controller = new AbortController();
      abortControllerRef.current = controller;

      const versaoAtual = ++versaoRenderRef.current;
      setAtualizandoPdf(true);

      try {
        const ehMarkdownNativo = docAtual.originMode === 'markdown_native';
        const { blob } = ehMarkdownNativo
          ? await exportarMarkdownNativoParaPdf({
              filename: docAtual.filename,
              markdown: markdownSerializado,
              theme: docAtual.theme ?? 'corporativo',
              pageSize: docAtual.pageSize ?? 'A4',
              footerPageNumbers: true,
              preview: true,
              overlays: listaOverlays,
              signal: controller.signal,
              onStatus: (mensagem) => setStatusServidor(mensagem),
            })
          : await exportarMarkdownParaPdf(
              docAtual.filename,
              markdownSerializado,
              listaAssets,
              docAtual.originalPdfBlob,
              docAtual.blocks,
              controller.signal,
              true,
              (mensagem) => setStatusServidor(mensagem),
              listaOverlays
            );

        if (versaoAtual === versaoRenderRef.current && blob.type === 'application/pdf') {
          setPdfRenderizado(blob);
          setStatusServidor(null);
        }
      } catch (erro) {
        if (erro instanceof DOMException && erro.name === 'AbortError') {
          return;
        }
      } finally {
        if (versaoAtual === versaoRenderRef.current) {
          setAtualizandoPdf(false);
          setStatusServidor(null);
        }
      }
    },
    []
  );

  /** Carrega documento, assets, snapshots e PDF inicial */
  useEffect(() => {
    carregadoInicialRef.current = false;
    abortControllerRef.current?.abort();

    Promise.all([
      obterDocumentoPorId(docId),
      listarAssetsDoDocumento(docId),
      listarSnapshots(docId),
    ]).then(([doc, listaAssets, listaSnaps]) => {
      if (!doc) {
        onVoltar();
        return;
      }

      const blocosIniciais = extrairBlocosLimpos(doc.markdown, doc.blocks);
      const markdownInicial = serializarBlocosParaApi(blocosIniciais);
      const overlaysIniciais = doc.overlays ?? [];

      setDocumento(doc);
      setAssets(listaAssets);
      setSnapshots(listaSnaps);
      setBlocos(blocosIniciais);
      setOverlays(overlaysIniciais);
      setTotalPaginasVisor(doc.pageCount || 1);

      if (doc.originalPdfBlob && doc.originalPdfBlob.size > 0) {
        setPdfRenderizado(doc.originalPdfBlob);
      }

      ultimoMarkdownSalvoRef.current = markdownInicial;
      ultimoMarkdownSnapshotRef.current = markdownInicial;
      ultimaChaveRenderRef.current = JSON.stringify({
        md: markdownInicial,
        theme: doc.theme,
        pageSize: doc.pageSize,
        overlays: overlaysIniciais,
      });
      carregadoInicialRef.current = true;

      const ehMarkdownNativo = doc.originMode === 'markdown_native';
      const possuiEdicoesSalvas =
        overlaysIniciais.length > 0 ||
        (Boolean(doc.blocks?.length) &&
          blocosIniciais.some((b) => {
            const blocoOrig = doc.blocks?.find((orig) => orig.id === b.id);
            return blocoOrig && b.conteudo.trim() !== blocoOrig.original_markdown.trim();
          }));

      if (ehMarkdownNativo || possuiEdicoesSalvas) {
        renderizarPdfAtualizado(doc, markdownInicial, listaAssets, overlaysIniciais);
      }
    });

    return () => {
      abortControllerRef.current?.abort();
    };
  }, [docId, onVoltar, renderizarPdfAtualizado]);

  /** Atualiza o conteúdo de um bloco editável */
  const handleAlterarBloco = (blocoId: string, novoConteudo: string) => {
    setBlocos((listaAtual) =>
      listaAtual.map((b) => (b.id === blocoId ? { ...b, conteudo: novoConteudo } : b))
    );
  };

  /** Auto-save no IndexedDB (300 ms) */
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

    return () => clearTimeout(timerSave);
  }, [blocos, documento]);

  /** Preview em tempo real (350 ms após pausa na digitação ou mudança de tema/overlays) */
  useEffect(() => {
    if (!documento || !carregadoInicialRef.current) return;

    const markdownSerializado = serializarBlocosParaApi(blocos);
    const chaveRender = JSON.stringify({
      md: markdownSerializado,
      theme: documento.theme,
      pageSize: documento.pageSize,
      overlays,
    });
    if (chaveRender === ultimaChaveRenderRef.current) return;

    const timerPreview = setTimeout(() => {
      ultimaChaveRenderRef.current = chaveRender;
      renderizarPdfAtualizado(documento, markdownSerializado, assets, overlays);
    }, 350);

    return () => clearTimeout(timerPreview);
  }, [blocos, documento, assets, overlays, renderizarPdfAtualizado]);

  /** Snapshot automático local a cada 5 minutos se houver mudança real (RN-07.2) */
  useEffect(() => {
    if (!documento) return;
    const timer = setInterval(async () => {
      const mdAtual = serializarBlocosParaApi(blocos);
      if (mdAtual !== ultimoMarkdownSnapshotRef.current) {
        await salvarSnapshot(documento.id, mdAtual, 'Snapshot automático', false, overlays);
        ultimoMarkdownSnapshotRef.current = mdAtual;
        setSnapshots(await listarSnapshots(documento.id));
      }
    }, INTERVALO_AUTO_SNAPSHOT_MS);

    return () => clearInterval(timer);
  }, [documento, blocos, overlays]);

  /** Altera tema CSS (RF-02) */
  const handleAlterarTheme = async (novoTema: TemaMarkdownPdf) => {
    if (!documento) return;
    const atualizado = { ...documento, theme: novoTema };
    setDocumento(atualizado);
    await atualizarDocumentoLocal(documento.id, { theme: novoTema });
  };

  /** Altera tamanho de página A4/Letter (RF-02) */
  const handleAlterarPageSize = async (novoTamanho: 'A4' | 'Letter') => {
    if (!documento) return;
    const atualizado = { ...documento, pageSize: novoTamanho };
    setDocumento(atualizado);
    await atualizarDocumentoLocal(documento.id, { pageSize: novoTamanho });
  };

  /** Adiciona overlay de assinatura ou imagem (RF-06) */
  const handleAdicionarOverlay = async (novoOverlay: OverlayItem) => {
    if (!documento || overlays.length >= 10) return;
    const proximos = [...overlays, novoOverlay];
    setOverlays(proximos);
    await atualizarDocumentoLocal(documento.id, { overlays: proximos });
  };

  const handleAtualizarOverlay = async (overlayId: string, parcial: Partial<OverlayItem>) => {
    if (!documento) return;
    const proximos = overlays.map((ov) => (ov.id === overlayId ? { ...ov, ...parcial } : ov));
    setOverlays(proximos);
    await atualizarDocumentoLocal(documento.id, { overlays: proximos });
  };

  const handleRemoverOverlay = async (overlayId: string) => {
    if (!documento) return;
    const proximos = overlays.filter((ov) => ov.id !== overlayId);
    setOverlays(proximos);
    await atualizarDocumentoLocal(documento.id, { overlays: proximos });
  };

  /** Reprocessa OCR forçado */
  const handleReprocessarOcr = async () => {
    if (!documento) return;
    setProcessandoOcr(true);
    try {
      const arquivo = new File([documento.originalPdfBlob], documento.filename, {
        type: 'application/pdf',
      });
      const resultado = await converterPdfParaMarkdown(arquivo, 'force', (mensagem) =>
        setStatusServidor(mensagem)
      );
      setBlocos(extrairBlocosLimpos(resultado.markdown, resultado.blocks));
    } finally {
      setProcessandoOcr(false);
      setStatusServidor(null);
    }
  };

  /** Abre o modal avançado de exportação PDF → Markdown (RF-01) */
  const handleAbrirExportarMarkdown = async () => {
    if (!documento) return;
    const markdownLimpo = gerarMarkdownLimpoParaCopia(blocos) + '\n';
    const nomeMd = documento.filename.replace(/\.pdf$/i, '') + '.md';

    if (documento.originMode !== 'markdown_native' && documento.originalPdfBlob.size > 0) {
      try {
        setStatusServidor('Preparando Markdown...');
        const res = await converterPdfParaMarkdownAvancado(
          documento.originalPdfBlob,
          documento.filename,
          { includeImages: true, ocrFallback: true },
          (msg) => setStatusServidor(msg)
        );
        // Usa o conteúdo editado atual no modal mantendo metadados e suporte a .ZIP
        setResultadoMdModal({
          ...res,
          filename: nomeMd,
          markdown: markdownLimpo,
          stats: {
            chars: markdownLimpo.length,
            words: markdownLimpo.split(/\s+/).filter(Boolean).length,
            estimated_tokens: Math.max(1, Math.ceil(markdownLimpo.length / 4)),
          },
        });
        return;
      } catch {
        // Fallback local imediato caso offline
      } finally {
        setStatusServidor(null);
      }
    }

    setResultadoMdModal({
      filename: nomeMd,
      markdown: markdownLimpo,
      page_count: totalPaginasVisor,
      extraction_mode: documento.extractionMode,
      stats: {
        chars: markdownLimpo.length,
        words: markdownLimpo.split(/\s+/).filter(Boolean).length,
        estimated_tokens: Math.max(1, Math.ceil(markdownLimpo.length / 4)),
      },
      images: [],
    });
  };

  /** Gestão essencial de páginas com snapshot prévio obrigatório (RF-05 / RN-05.4) */
  const handleTransformarPaginas = async (
    order: number[],
    rotations: Record<number, number>,
    mergeFiles: File[]
  ) => {
    if (!documento || documento.originalPdfBlob.size === 0) return;
    setTransformandoPaginas(true);
    try {
      const mdAtual = serializarBlocosParaApi(blocos);
      await salvarSnapshot(documento.id, mdAtual, 'Antes de reorganizar páginas', false, overlays);
      setSnapshots(await listarSnapshots(documento.id));

      const res = await transformarPaginasPdf({
        originalPdfBlob: documento.originalPdfBlob,
        filename: documento.filename,
        order,
        rotations,
        mergeFiles,
        blocks: documento.blocks,
        markdown: mdAtual,
        onStatus: (msg) => setStatusServidor(msg),
      });

      const novoBlob = base64ParaPdfBlob(res.pdf_base64);
      const docAtualizado: DocumentoLocal = {
        ...documento,
        pageCount: res.page_count,
        markdown: res.markdown,
        sections: res.sections,
        blocks: res.blocks,
        originalPdfBlob: novoBlob,
        updatedAt: Date.now(),
      };

      await atualizarDocumentoLocal(documento.id, docAtualizado);
      const novosBlocos = extrairBlocosLimpos(res.markdown, res.blocks);
      setDocumento(docAtualizado);
      setBlocos(novosBlocos);
      setPdfRenderizado(novoBlob);
      ultimoMarkdownSalvoRef.current = res.markdown;
      ultimoMarkdownSnapshotRef.current = res.markdown;
    } finally {
      setTransformandoPaginas(false);
      setStatusServidor(null);
    }
  };

  /** Descarta imediatamente o PDF da memória RAM do servidor (RF-08 / RN-08.5) */
  const handleLimparServidor = async () => {
    if (!documento || documento.originalPdfBlob.size === 0) return;
    setStatusServidor('Removendo da RAM do servidor...');
    try {
      await limparCacheServidor(documento.originalPdfBlob);
      setStatusServidor('Removido do servidor');
      setTimeout(() => setStatusServidor(null), 2000);
    } catch {
      setStatusServidor(null);
    }
  };

  /** Baixa o PDF final compactado com opções de privacidade/senha AES-256 (RF-08) */
  const handleConfirmarDownloadPdf = async (security?: SecurityOptions) => {
    if (!documento) return;
    setExportando(true);
    try {
      const markdownSerializado = serializarBlocosParaApi(blocos);
      const ehMarkdownNativo = documento.originMode === 'markdown_native';

      const { blob, downloadName } = ehMarkdownNativo
        ? await exportarMarkdownNativoParaPdf({
            filename: documento.filename,
            markdown: markdownSerializado,
            theme: documento.theme ?? 'corporativo',
            pageSize: documento.pageSize ?? 'A4',
            footerPageNumbers: true,
            preview: false,
            overlays,
            security,
            onStatus: (mensagem) => setStatusServidor(mensagem),
          })
        : await exportarMarkdownParaPdf(
            documento.filename,
            markdownSerializado,
            assets,
            documento.originalPdfBlob,
            documento.blocks,
            undefined,
            false,
            (mensagem) => setStatusServidor(mensagem),
            overlays,
            security
          );

      // Não sobrescreve o visor com PDF criptografado por senha (RN-08.2)
      if (!security && blob.type === 'application/pdf') {
        setPdfRenderizado(blob);
      }
      baixarBlobComoArquivo(blob, downloadName);
      setMostrarModalDownload(false);
    } finally {
      setExportando(false);
      setStatusServidor(null);
    }
  };

  if (!documento) {
    return null;
  }

  return (
    <div className="workspace">
      <WorkspaceBar
        filename={documento.filename}
        originMode={documento.originMode}
        theme={documento.theme}
        pageSize={documento.pageSize}
        totalAlteracoes={diffsAtuais.length}
        salvando={salvando}
        processandoOcr={processandoOcr}
        statusServidor={statusServidor}
        onVoltar={onVoltar}
        onAlterarTheme={handleAlterarTheme}
        onAlterarPageSize={handleAlterarPageSize}
        onReprocessarOcr={handleReprocessarOcr}
        onExportarMarkdown={handleAbrirExportarMarkdown}
        onAbrirDiff={() => setMostrarDiff(true)}
        onAbrirHistorico={() => setMostrarHistorico(true)}
        onAbrirAssinatura={() => setMostrarAssinatura(true)}
        onLimparServidor={handleLimparServidor}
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
            overlays={overlays}
            onAtualizarOverlay={handleAtualizarOverlay}
            onRemoverOverlay={handleRemoverOverlay}
            transformandoPaginas={transformandoPaginas}
            onTransformarPaginas={
              documento.originMode !== 'markdown_native' ? handleTransformarPaginas : undefined
            }
            onTotalPaginasChange={setTotalPaginasVisor}
          />
        </div>
      </main>

      <footer className="workspace__rodape">
        <button
          type="button"
          className="workspace__download"
          onClick={() => setMostrarModalDownload(true)}
          disabled={exportando}
        >
          {exportando ? <Loader2 size={18} /> : <Download size={18} />}
          <span>{exportando ? 'GERANDO PDF...' : 'DOWNLOAD PDF'}</span>
        </button>
      </footer>

      {resultadoMdModal && (
        <MdExportModal
          resultado={resultadoMdModal}
          gerandoZip={gerandoZip}
          onFechar={() => setResultadoMdModal(null)}
          onBaixarMd={() => {
            const blobMd = new Blob([resultadoMdModal.markdown], {
              type: 'text/markdown;charset=utf-8',
            });
            baixarBlobComoArquivo(blobMd, resultadoMdModal.filename);
          }}
          onBaixarZip={
            documento.originMode !== 'markdown_native' && documento.originalPdfBlob.size > 0
              ? async () => {
                  setGerandoZip(true);
                  try {
                    const { blob, downloadName } = await baixarZipMarkdownComImagens(
                      documento.originalPdfBlob,
                      documento.filename
                    );
                    baixarBlobComoArquivo(blob, downloadName);
                  } finally {
                    setGerandoZip(false);
                  }
                }
              : undefined
          }
        />
      )}

      {mostrarDiff && (
        <DiffViewer
          diffs={diffsAtuais}
          onReverterBloco={(blocoId, textoOriginal) => {
            handleAlterarBloco(blocoId, textoOriginal);
          }}
          onFechar={() => setMostrarDiff(false)}
        />
      )}

      {mostrarHistorico && (
        <VersionHistory
          snapshots={snapshots}
          onSalvarMarco={async (label) => {
            const mdAtual = serializarBlocosParaApi(blocos);
            await salvarSnapshot(documento.id, mdAtual, label, true, overlays);
            ultimoMarkdownSnapshotRef.current = mdAtual;
            setSnapshots(await listarSnapshots(documento.id));
          }}
          onRestaurar={(snap) => {
            const restaurados = extrairBlocosLimpos(snap.markdown, documento.blocks);
            setBlocos(restaurados);
            if (snap.overlays) {
              setOverlays(snap.overlays);
            }
            setMostrarHistorico(false);
          }}
          onExcluir={async (snapId) => {
            await excluirSnapshot(snapId);
            setSnapshots(await listarSnapshots(documento.id));
          }}
          onFechar={() => setMostrarHistorico(false)}
        />
      )}

      {mostrarAssinatura && (
        <SignaturePadModal
          totalPaginas={totalPaginasVisor}
          onAdicionarOverlay={handleAdicionarOverlay}
          onFechar={() => setMostrarAssinatura(false)}
        />
      )}

      {mostrarModalDownload && (
        <DownloadSecurityModal
          totalTarjasLgpd={totalTarjasLgpd}
          exportando={exportando}
          onConfirmarDownload={handleConfirmarDownloadPdf}
          onFechar={() => setMostrarModalDownload(false)}
        />
      )}
    </div>
  );
}
