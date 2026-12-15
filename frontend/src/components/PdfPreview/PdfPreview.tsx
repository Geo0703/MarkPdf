import { useEffect, useRef, useState } from 'react';
import { ExternalLink, Layers, Trash2, ZoomIn, ZoomOut } from 'lucide-react';
import * as pdfjsLib from 'pdfjs-dist';
import pdfWorkerUrl from 'pdfjs-dist/build/pdf.worker.min.mjs?url';
import type { OverlayItem } from '../../db/database';
import { PageOrganizer } from '../PageOrganizer/PageOrganizer';
import './PdfPreview.css';

// Configura o Web Worker do PDF.js empacotado localmente pelo Vite (funciona no GitHub Pages e PWA)
pdfjsLib.GlobalWorkerOptions.workerSrc = pdfWorkerUrl;

interface PdfPreviewProps {
  /** Blob do PDF atual (original ao abrir, ou já com o Patching In-Place / Tema aplicado) */
  pdfBlob: Blob | null;
  /** Indica se o back-end está gerando silenciosamente uma nova versão do PDF */
  atualizando: boolean;
  /** Lista de overlays (assinaturas/imagens) posicionados em % sobre as páginas (RF-06) */
  overlays?: OverlayItem[];
  /** Atualiza posição/tamanho de um overlay em coordenadas percentuais (RN-06.1) */
  onAtualizarOverlay?: (overlayId: string, parcial: Partial<OverlayItem>) => void;
  /** Remove um overlay da página */
  onRemoverOverlay?: (overlayId: string) => void;
  /** Indica se a transformação estrutural de páginas está em andamento (RF-05) */
  transformandoPaginas?: boolean;
  /** Callback para aplicar reordenação, rotação, exclusão ou mesclagem de páginas (RF-05) */
  onTransformarPaginas?: (
    order: number[],
    rotations: Record<number, number>,
    mergeFiles: File[]
  ) => Promise<void>;
  /** Notifica o total de páginas detectado pelo PDF.js */
  onTotalPaginasChange?: (total: number) => void;
}

const ZOOM_MIN = 0.7;
const ZOOM_MAX = 2.0;
const ZOOM_PASSO = 0.15;
const MAX_DPR_PREVIEW = 1.5;

/**
 * Calcula a ordem de renderização priorizando as páginas mais próximas da área visível
 * atual no viewport, para que o usuário veja a mudança imediatamente mesmo em PDFs longos.
 */
function ordenarPaginasPorVisibilidade(
  totalPaginas: number,
  viewportEl: HTMLDivElement | null,
  containerEl: HTMLDivElement | null
): number[] {
  const todas = Array.from({ length: totalPaginas }, (_, idx) => idx + 1);
  if (!viewportEl || !containerEl || containerEl.children.length === 0) {
    return todas;
  }

  const centroViewport = viewportEl.scrollTop + viewportEl.clientHeight / 2;
  const distancias = todas.map((numPagina) => {
    const el = containerEl.children[numPagina - 1] as HTMLElement | undefined;
    if (!el) return { numPagina, dist: Number.MAX_SAFE_INTEGER };
    const centroEl = el.offsetTop + el.offsetHeight / 2;
    return { numPagina, dist: Math.abs(centroEl - centroViewport) };
  });

  distancias.sort((a, b) => a.dist - b.dist);
  return distancias.map((item) => item.numPagina);
}

/**
 * Visor do PDF real renderizado via PDF.js em `<canvas>`:
 * - Funciona nativamente no celular (iOS/Android) e no desktop sem depender de `<iframe>`.
 * - Integra a gaveta organizadora de páginas `.page-organizer` (RF-05).
 * - Exibe camada de overlays (assinaturas/imagens) interativos com coordenadas em % (RF-06).
 */
export function PdfPreview({
  pdfBlob,
  atualizando,
  overlays = [],
  onAtualizarOverlay,
  onRemoverOverlay,
  transformandoPaginas = false,
  onTransformarPaginas,
  onTotalPaginasChange,
}: PdfPreviewProps) {
  const [pdfUrl, setPdfUrl] = useState<string | null>(null);
  const [totalPaginas, setTotalPaginas] = useState<number>(0);
  const [zoom, setZoom] = useState<number>(1.0);
  const [larguraViewport, setLarguraViewport] = useState<number>(0);
  const [erroRender, setErroRender] = useState<string | null>(null);
  const [carregandoInicial, setCarregandoInicial] = useState<boolean>(true);
  const [mostrarOrganizador, setMostrarOrganizador] = useState<boolean>(false);

  const viewportRef = useRef<HTMLDivElement | null>(null);
  const paginasContainerRef = useRef<HTMLDivElement | null>(null);
  const idRenderRef = useRef<number>(0);

  /** Mantém ObjectURL atualizado para o botão "Abrir em nova aba" */
  useEffect(() => {
    if (!pdfBlob || pdfBlob.size === 0) {
      setPdfUrl(null);
      return;
    }

    const urlTemporaria = URL.createObjectURL(pdfBlob);
    setPdfUrl(urlTemporaria);

    return () => {
      URL.revokeObjectURL(urlTemporaria);
    };
  }, [pdfBlob]);

  /** Observa a largura útil do visor para ajustar automaticamente a escala das páginas */
  useEffect(() => {
    const elemento = viewportRef.current;
    if (!elemento) return;

    const atualizarLargura = () => {
      if (elemento.clientWidth <= 0) return;
      const larguraUtil = Math.max(240, Math.floor(elemento.clientWidth - 32));
      setLarguraViewport((anterior) =>
        Math.abs(anterior - larguraUtil) > 8 ? larguraUtil : anterior
      );
    };

    atualizarLargura();
    const observador = new ResizeObserver(atualizarLargura);
    observador.observe(elemento);

    return () => {
      observador.disconnect();
    };
  }, []);

  /**
   * Renderiza página a página priorizando a área visível atual e faz a troca atômica
   * de cada `<canvas>` via double-buffering (zero piscada e scroll preservado).
   */
  useEffect(() => {
    if (!pdfBlob || pdfBlob.size === 0 || larguraViewport <= 0) return;

    const idRenderAtual = ++idRenderRef.current;
    let cancelado = false;
    let loadingTask: pdfjsLib.PDFDocumentLoadingTask | null = null;
    let pdfDoc: pdfjsLib.PDFDocumentProxy | null = null;

    async function renderizarSilenciosamente() {
      try {
        const arrayBuffer = await pdfBlob!.arrayBuffer();
        if (cancelado || idRenderAtual !== idRenderRef.current) return;

        loadingTask = pdfjsLib.getDocument({ data: arrayBuffer });
        pdfDoc = await loadingTask.promise;
        if (cancelado || idRenderAtual !== idRenderRef.current) return;

        const container = paginasContainerRef.current;
        const viewportEl = viewportRef.current;
        if (!container || !viewportEl) return;

        const total = pdfDoc.numPages;
        const dpr = Math.min(window.devicePixelRatio || 1, MAX_DPR_PREVIEW);

        while (container.children.length > total) {
          container.lastElementChild?.remove();
        }
        for (let idx = container.children.length; idx < total; idx++) {
          const wrapper = document.createElement('div');
          wrapper.className = 'pdf-preview__pagina';
          wrapper.dataset.page = String(idx + 1);

          const canvas = document.createElement('canvas');
          canvas.className = 'pdf-preview__canvas';
          wrapper.appendChild(canvas);

          const legenda = document.createElement('span');
          legenda.className = 'pdf-preview__numero-pagina';
          wrapper.appendChild(legenda);

          container.appendChild(wrapper);
        }

        for (let idx = 0; idx < total; idx++) {
          const legenda = container.children[idx]?.querySelector('.pdf-preview__numero-pagina');
          if (legenda) {
            legenda.textContent = `Página ${idx + 1} de ${total}`;
          }
        }

        setTotalPaginas(total);
        onTotalPaginasChange?.(total);
        setErroRender(null);

        const ordemRender = ordenarPaginasPorVisibilidade(total, viewportEl, container);

        for (const numPagina of ordemRender) {
          const pagina = await pdfDoc.getPage(numPagina);
          if (cancelado || idRenderAtual !== idRenderRef.current) return;

          const viewportBase = pagina.getViewport({ scale: 1 });
          const escalaAjuste = (larguraViewport / viewportBase.width) * zoom;
          const viewportCss = pagina.getViewport({ scale: escalaAjuste });
          const viewportHiDpi = pagina.getViewport({ scale: escalaAjuste * dpr });

          const offscreen = document.createElement('canvas');
          offscreen.width = Math.floor(viewportHiDpi.width);
          offscreen.height = Math.floor(viewportHiDpi.height);
          const ctxOffscreen = offscreen.getContext('2d');

          if (ctxOffscreen) {
            await pagina.render({
              canvasContext: ctxOffscreen,
              viewport: viewportHiDpi,
            }).promise;
          }

          if (cancelado || idRenderAtual !== idRenderRef.current) return;

          const wrapper = container.children[numPagina - 1];
          const canvasVisivel = wrapper?.querySelector('canvas');
          if (canvasVisivel) {
            const scrollTopAnterior = viewportEl.scrollTop;
            const scrollLeftAnterior = viewportEl.scrollLeft;

            canvasVisivel.width = offscreen.width;
            canvasVisivel.height = offscreen.height;
            canvasVisivel.style.width = `${Math.floor(viewportCss.width)}px`;
            canvasVisivel.style.height = `${Math.floor(viewportCss.height)}px`;

            const ctxVisivel = canvasVisivel.getContext('2d');
            if (ctxVisivel) {
              ctxVisivel.drawImage(offscreen, 0, 0);
            }

            viewportEl.scrollTop = scrollTopAnterior;
            viewportEl.scrollLeft = scrollLeftAnterior;
          }

          setCarregandoInicial(false);
        }
      } catch {
        if (!cancelado && idRenderAtual === idRenderRef.current) {
          setErroRender('Não foi possível renderizar o PDF inline. Use o botão "Abrir".');
          setCarregandoInicial(false);
        }
      } finally {
        if (pdfDoc) {
          await pdfDoc.destroy().catch(() => undefined);
        }
      }
    }

    renderizarSilenciosamente();

    return () => {
      cancelado = true;
      if (loadingTask) {
        loadingTask.destroy().catch(() => undefined);
      }
    };
  }, [pdfBlob, larguraViewport, zoom, onTotalPaginasChange]);

  const diminuirZoom = () =>
    setZoom((z) => Math.max(ZOOM_MIN, Number((z - ZOOM_PASSO).toFixed(2))));
  const aumentarZoom = () =>
    setZoom((z) => Math.min(ZOOM_MAX, Number((z + ZOOM_PASSO).toFixed(2))));
  const resetarZoom = () => setZoom(1.0);

  return (
    <section className="pdf-preview" aria-label="Visor do PDF renderizado">
      <div className="pdf-preview__cabecalho">
        <div className="pdf-preview__titulo-grupo">
          <span className="pdf-preview__titulo">.PDF – Visualização real</span>
          {totalPaginas > 0 && (
            <span className="pdf-preview__contador">
              {totalPaginas} {totalPaginas === 1 ? 'página' : 'páginas'}
            </span>
          )}
        </div>

        <div className="pdf-preview__controles">
          {atualizando && (
            <span
              className="pdf-preview__status"
              role="status"
              aria-live="polite"
              title="Atualizando PDF automaticamente"
            >
              <span className="pdf-preview__status-ponto" aria-hidden="true" />
              <span>Sincronizando</span>
            </span>
          )}

          {onTransformarPaginas && (
            <button
              type="button"
              className={`pdf-preview__botao ${
                mostrarOrganizador ? 'pdf-preview__botao--ativo' : ''
              }`}
              onClick={() => setMostrarOrganizador((v) => !v)}
              title="Reordenar, girar, excluir ou mesclar páginas"
            >
              <Layers size={13} />
              <span>Páginas</span>
            </button>
          )}

          <div className="pdf-preview__zoom" role="group" aria-label="Controles de zoom">
            <button
              type="button"
              className="pdf-preview__botao pdf-preview__botao--icone"
              onClick={diminuirZoom}
              disabled={zoom <= ZOOM_MIN}
              title="Diminuir zoom"
              aria-label="Diminuir zoom"
            >
              <ZoomOut size={13} />
            </button>
            <button
              type="button"
              className="pdf-preview__botao pdf-preview__botao--zoom"
              onClick={resetarZoom}
              title="Ajustar à largura"
            >
              {Math.round(zoom * 100)}%
            </button>
            <button
              type="button"
              className="pdf-preview__botao pdf-preview__botao--icone"
              onClick={aumentarZoom}
              disabled={zoom >= ZOOM_MAX}
              title="Aumentar zoom"
              aria-label="Aumentar zoom"
            >
              <ZoomIn size={13} />
            </button>
          </div>

          {pdfUrl && (
            <a
              href={pdfUrl}
              target="_blank"
              rel="noopener noreferrer"
              className="pdf-preview__botao"
              title="Abrir PDF em nova aba"
            >
              <ExternalLink size={13} />
              <span>Abrir</span>
            </a>
          )}
        </div>
      </div>

      {/* Gaveta retrátil de gestão de páginas (RF-05) */}
      {mostrarOrganizador && onTransformarPaginas && (
        <PageOrganizer
          pdfBlob={pdfBlob}
          aplicando={transformandoPaginas}
          onAplicar={async (order, rotations, mergeFiles) => {
            await onTransformarPaginas(order, rotations, mergeFiles);
            setMostrarOrganizador(false);
          }}
          onFechar={() => setMostrarOrganizador(false)}
        />
      )}

      {/* Barra de ajuste fino de overlays posicionados em % (RF-06 — independente do zoom) */}
      {overlays.length > 0 && onAtualizarOverlay && onRemoverOverlay && (
        <div className="pdf-preview__overlays-bar" aria-label="Overlays inseridos no PDF">
          <span className="pdf-preview__overlays-titulo">
            Overlays ({overlays.length}/10):
          </span>
          {overlays.map((ov) => (
            <div key={ov.id} className="pdf-preview__overlay-chip">
              <span>
                {ov.type === 'signature' ? 'Assinatura' : 'Imagem'} · Pág.{ov.page}
              </span>
              <label title="Posição horizontal (%)">
                X
                <input
                  type="number"
                  min={0}
                  max={90}
                  value={Math.round(ov.x_pct)}
                  onChange={(e) =>
                    onAtualizarOverlay(ov.id, { x_pct: Number(e.target.value) || 0 })
                  }
                />
                %
              </label>
              <label title="Posição vertical (%)">
                Y
                <input
                  type="number"
                  min={0}
                  max={95}
                  value={Math.round(ov.y_pct)}
                  onChange={(e) =>
                    onAtualizarOverlay(ov.id, { y_pct: Number(e.target.value) || 0 })
                  }
                />
                %
              </label>
              <label title="Largura (%)">
                L
                <input
                  type="number"
                  min={5}
                  max={80}
                  value={Math.round(ov.width_pct)}
                  onChange={(e) =>
                    onAtualizarOverlay(ov.id, { width_pct: Number(e.target.value) || 10 })
                  }
                />
                %
              </label>
              <button
                type="button"
                className="pdf-preview__overlay-remover"
                onClick={() => onRemoverOverlay(ov.id)}
                aria-label="Remover overlay"
              >
                <Trash2 size={12} />
              </button>
            </div>
          ))}
        </div>
      )}

      <div ref={viewportRef} className="pdf-preview__viewport">
        {erroRender ? (
          <p className="pdf-preview__erro">{erroRender}</p>
        ) : (
          <>
            {carregandoInicial && (
              <p className="pdf-preview__aviso">Carregando visualização do PDF...</p>
            )}
            <div ref={paginasContainerRef} className="pdf-preview__paginas" />
          </>
        )}
      </div>
    </section>
  );
}
