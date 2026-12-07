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

/**
 * Visor do PDF real renderizado via PDF.js em `<canvas>`:
 * - Funciona nativamente no celular (iOS/Android) e no desktop sem depender de `<iframe>`.
 * - Usa renderização offscreen (double-buffering) para atualizar o PDF de forma imperceptível,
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
   * Renderiza todas as páginas do PDF em canvases offscreen e realiza a troca atômica
   * no DOM preservando `scrollTop` e `scrollLeft` — atualização totalmente transparente.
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

        const dpr = Math.min(window.devicePixelRatio || 1, 2.5);
        const fragmento = document.createDocumentFragment();

        for (let numPagina = 1; numPagina <= pdfDoc.numPages; numPagina++) {
          const pagina = await pdfDoc.getPage(numPagina);
          if (cancelado || idRenderAtual !== idRenderRef.current) return;

          const viewportBase = pagina.getViewport({ scale: 1 });
          const escalaAjuste = (larguraViewport / viewportBase.width) * zoom;
          const viewportCss = pagina.getViewport({ scale: escalaAjuste });
          const viewportHiDpi = pagina.getViewport({ scale: escalaAjuste * dpr });

          // Cria canvas offscreen com nitidez HiDPI/Retina
          const canvas = document.createElement('canvas');
          canvas.className = 'pdf-preview__canvas';
          canvas.width = Math.floor(viewportHiDpi.width);
          canvas.height = Math.floor(viewportHiDpi.height);
          canvas.style.width = `${Math.floor(viewportCss.width)}px`;
          canvas.style.height = `${Math.floor(viewportCss.height)}px`;

          const contexto = canvas.getContext('2d');
          if (contexto) {
            await pagina.render({
              canvasContext: contexto,
              viewport: viewportHiDpi,
            }).promise;
          }

          if (cancelado || idRenderAtual !== idRenderRef.current) return;

          const wrapperPagina = document.createElement('div');
          wrapperPagina.className = 'pdf-preview__pagina';
          wrapperPagina.appendChild(canvas);

          const legenda = document.createElement('span');
          legenda.className = 'pdf-preview__numero-pagina';
          legenda.textContent = `Página ${numPagina} de ${pdfDoc.numPages}`;
          wrapperPagina.appendChild(legenda);

          fragmento.appendChild(wrapperPagina);
        }

        if (cancelado || idRenderAtual !== idRenderRef.current) return;

        // Troca atômica preservando a posição exata de rolagem do usuário
        const container = paginasContainerRef.current;
        const viewportEl = viewportRef.current;
        if (container && viewportEl) {
          const scrollTopAnterior = viewportEl.scrollTop;
          const scrollLeftAnterior = viewportEl.scrollLeft;

          container.replaceChildren(fragmento);

          viewportEl.scrollTop = scrollTopAnterior;
          viewportEl.scrollLeft = scrollLeftAnterior;
        }

        setTotalPaginas(pdfDoc.numPages);
        setErroRender(null);
        setCarregandoInicial(false);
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
