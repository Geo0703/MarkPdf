import { useEffect, useRef, useState } from 'react';
import { ExternalLink, ZoomIn, ZoomOut } from 'lucide-react';
import * as pdfjsLib from 'pdfjs-dist';
import pdfWorkerUrl from 'pdfjs-dist/build/pdf.worker.min.mjs?url';
import './PdfPreview.css';

// Configura o Web Worker do PDF.js empacotado localmente pelo Vite (funciona no GitHub Pages e PWA)
pdfjsLib.GlobalWorkerOptions.workerSrc = pdfWorkerUrl;

interface PdfPreviewProps {
  /** Blob do PDF atual (original ao abrir, ou já com o Patching In-Place + Reflow aplicado) */
  pdfBlob: Blob | null;
  /** Indica se o back-end está gerando silenciosamente uma nova versão do PDF */
  atualizando: boolean;
}

const ZOOM_MIN = 0.7;
const ZOOM_MAX = 2.0;
const ZOOM_PASSO = 0.15;
// Limite de DPR equilibrado entre nitidez e velocidade de desenho no canvas (desktop e mobile)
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
 * - Prioriza a página visível no viewport e troca cada `<canvas>` in-place (double-buffering),
 *   sem piscadas e mantendo exatamente a posição de rolagem do usuário.
 */
export function PdfPreview({ pdfBlob, atualizando }: PdfPreviewProps) {
  const [pdfUrl, setPdfUrl] = useState<string | null>(null);
  const [totalPaginas, setTotalPaginas] = useState<number>(0);
  const [zoom, setZoom] = useState<number>(1.0);
  const [larguraViewport, setLarguraViewport] = useState<number>(0);
  const [erroRender, setErroRender] = useState<string | null>(null);
  const [carregandoInicial, setCarregandoInicial] = useState<boolean>(true);

  const viewportRef = useRef<HTMLDivElement | null>(null);
  const paginasContainerRef = useRef<HTMLDivElement | null>(null);
  const idRenderRef = useRef<number>(0);

  /** Mantém ObjectURL atualizado para o botão "Abrir em nova aba" */
  useEffect(() => {
    if (!pdfBlob) {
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
      // Evita renderizar enquanto o painel estiver oculto na aba mobile (display: none)
      if (elemento.clientWidth <= 0) return;
      // Desconta o padding horizontal (32px) para evitar rolagem horizontal desnecessária em 100%
      const larguraUtil = Math.max(240, Math.floor(elemento.clientWidth - 32));
      setLarguraViewport((anterior) => (Math.abs(anterior - larguraUtil) > 8 ? larguraUtil : anterior));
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
    if (!pdfBlob || larguraViewport <= 0) return;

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

        // Garante exatamente `total` wrappers de página reutilizando os existentes (sem desmontar DOM)
        while (container.children.length > total) {
          container.lastElementChild?.remove();
        }
        for (let idx = container.children.length; idx < total; idx++) {
          const wrapper = document.createElement('div');
          wrapper.className = 'pdf-preview__pagina';

          const canvas = document.createElement('canvas');
          canvas.className = 'pdf-preview__canvas';
          wrapper.appendChild(canvas);

          const legenda = document.createElement('span');
          legenda.className = 'pdf-preview__numero-pagina';
          wrapper.appendChild(legenda);

          container.appendChild(wrapper);
        }

        // Atualiza legendas de contagem (ex: caso paginação automática tenha adicionado página)
        for (let idx = 0; idx < total; idx++) {
          const legenda = container.children[idx]?.querySelector('.pdf-preview__numero-pagina');
          if (legenda) {
            legenda.textContent = `Página ${idx + 1} de ${total}`;
          }
        }

        setTotalPaginas(total);
        setErroRender(null);

        // Renderiza primeiro a página visível no scroll atual, depois as demais em segundo plano
        const ordemRender = ordenarPaginasPorVisibilidade(total, viewportEl, container);

        for (const numPagina of ordemRender) {
          const pagina = await pdfDoc.getPage(numPagina);
          if (cancelado || idRenderAtual !== idRenderRef.current) return;

          const viewportBase = pagina.getViewport({ scale: 1 });
          const escalaAjuste = (larguraViewport / viewportBase.width) * zoom;
          const viewportCss = pagina.getViewport({ scale: escalaAjuste });
          const viewportHiDpi = pagina.getViewport({ scale: escalaAjuste * dpr });

          // Renderiza primeiro em canvas offscreen para evitar qualquer piscada na tela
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
  }, [pdfBlob, larguraViewport, zoom]);

  const diminuirZoom = () => setZoom((z) => Math.max(ZOOM_MIN, Number((z - ZOOM_PASSO).toFixed(2))));
  const aumentarZoom = () => setZoom((z) => Math.min(ZOOM_MAX, Number((z + ZOOM_PASSO).toFixed(2))));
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
