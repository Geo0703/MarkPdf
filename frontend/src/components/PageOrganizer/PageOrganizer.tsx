import { useEffect, useRef, useState } from 'react';
import {
  ArrowDown,
  ArrowUp,
  Check,
  FilePlus2,
  RotateCw,
  Trash2,
  X,
} from 'lucide-react';
import * as pdfjsLib from 'pdfjs-dist';
import './PageOrganizer.css';

interface ItemPagina {
  paginaOriginal: number;
  rotacao: number;
  miniaturaUrl: string;
}

interface PageOrganizerProps {
  /** Blob do PDF atual para gerar miniaturas em baixa resolução via pdfjs-dist */
  pdfBlob: Blob | null;
  /** Indica se a transformação está sendo enviada ao servidor */
  aplicando: boolean;
  /** Aplica a nova ordem, rotações e eventuais arquivos PDF extras para mesclar */
  onAplicar: (
    order: number[],
    rotations: Record<number, number>,
    mergeFiles: File[]
  ) => Promise<void>;
  /** Fecha a gaveta organizadora */
  onFechar: () => void;
}

/**
 * Gaveta retrátil de gestão essencial de páginas (RF-05 — Metodologia BEM `.page-organizer`).
 * Suporta reordenação (botões mobile + drag-and-drop desktop), rotação 90°, exclusão
 * (protegendo mínimo de 1 página — RN-05.1) e mesclagem de PDFs extras.
 */
export function PageOrganizer({
  pdfBlob,
  aplicando,
  onAplicar,
  onFechar,
}: PageOrganizerProps) {
  const [itens, setItens] = useState<ItemPagina[]>([]);
  const [arquivosMesclar, setArquivosMesclar] = useState<File[]>([]);
  const [carregandoMiniaturas, setCarregandoMiniaturas] = useState(true);
  const [idxArrastando, setIdxArrastando] = useState<number | null>(null);
  const inputMergeRef = useRef<HTMLInputElement | null>(null);

  useEffect(() => {
    if (!pdfBlob || pdfBlob.size === 0) {
      setItens([]);
      setCarregandoMiniaturas(false);
      return;
    }

    let cancelado = false;
    setCarregandoMiniaturas(true);

    async function gerarMiniaturas() {
      let pdfDoc: pdfjsLib.PDFDocumentProxy | null = null;
      try {
        const buffer = await pdfBlob!.arrayBuffer();
        pdfDoc = await pdfjsLib.getDocument({ data: buffer }).promise;
        const gerados: ItemPagina[] = [];

        for (let p = 1; p <= pdfDoc.numPages; p += 1) {
          if (cancelado) return;
          const pagina = await pdfDoc.getPage(p);
          const vpBase = pagina.getViewport({ scale: 1 });
          const escala = 110 / vpBase.width;
          const vp = pagina.getViewport({ scale: escala });

          const canvas = document.createElement('canvas');
          canvas.width = Math.floor(vp.width);
          canvas.height = Math.floor(vp.height);
          const ctx = canvas.getContext('2d');
          if (ctx) {
            await pagina.render({ canvasContext: ctx, viewport: vp }).promise;
          }
          gerados.push({
            paginaOriginal: p,
            rotacao: 0,
            miniaturaUrl: canvas.toDataURL('image/png'),
          });
        }

        if (!cancelado) {
          setItens(gerados);
        }
      } finally {
        if (pdfDoc) {
          await pdfDoc.destroy().catch(() => undefined);
        }
        if (!cancelado) {
          setCarregandoMiniaturas(false);
        }
      }
    }

    gerarMiniaturas();
    return () => {
      cancelado = true;
    };
  }, [pdfBlob]);

  const moverItem = (origem: number, destino: number) => {
    if (destino < 0 || destino >= itens.length || origem === destino) return;
    setItens((lista) => {
      const copia = [...lista];
      const [removido] = copia.splice(origem, 1);
      copia.splice(destino, 0, removido);
      return copia;
    });
  };

  const girarItem = (idx: number) => {
    setItens((lista) =>
      lista.map((item, i) =>
        i === idx ? { ...item, rotacao: (item.rotacao + 90) % 360 } : item
      )
    );
  };

  const excluirItem = (idx: number) => {
    // RN-05.1: impede exclusão da última página restante
    if (itens.length <= 1) return;
    setItens((lista) => lista.filter((_, i) => i !== idx));
  };

  const handleSelecionarMerge = (files: FileList | null) => {
    if (!files || files.length === 0) return;
    const pdfs = Array.from(files).filter((f) => f.name.toLowerCase().endsWith('.pdf'));
    setArquivosMesclar((atual) => [...atual, ...pdfs]);
  };

  const handleConfirmar = async () => {
    if (itens.length < 1) return;
    const order = itens.map((item) => item.paginaOriginal);
    const rotations: Record<number, number> = {};
    for (const item of itens) {
      if (item.rotacao !== 0) {
        rotations[item.paginaOriginal] = item.rotacao;
      }
    }
    await onAplicar(order, rotations, arquivosMesclar);
  };

  return (
    <div className="page-organizer" aria-label="Organizador de páginas do PDF">
      <div className="page-organizer__topo">
        <strong className="page-organizer__titulo">
          Organizar Páginas ({itens.length})
        </strong>
        <div className="page-organizer__topo-acoes">
          <input
            ref={inputMergeRef}
            type="file"
            accept="application/pdf,.pdf"
            multiple
            hidden
            onChange={(e) => handleSelecionarMerge(e.target.files)}
          />
          <button
            type="button"
            className="page-organizer__botao"
            onClick={() => inputMergeRef.current?.click()}
            disabled={aplicando}
          >
            <FilePlus2 size={13} />
            <span>+ Mesclar PDF</span>
          </button>
          <button
            type="button"
            className="page-organizer__botao page-organizer__botao--primario"
            onClick={handleConfirmar}
            disabled={aplicando || itens.length < 1}
          >
            <Check size={13} />
            <span>{aplicando ? 'Aplicando...' : 'Aplicar'}</span>
          </button>
          <button
            type="button"
            className="page-organizer__fechar"
            onClick={onFechar}
            aria-label="Fechar organizador de páginas"
          >
            <X size={16} />
          </button>
        </div>
      </div>

      {arquivosMesclar.length > 0 && (
        <div className="page-organizer__merge-lista">
          <span>Anexos para mesclar ao final:</span>
          {arquivosMesclar.map((arq, idx) => (
            <span key={`${arq.name}-${idx}`} className="page-organizer__merge-chip">
              {arq.name}
              <button
                type="button"
                className="page-organizer__merge-remover"
                onClick={() =>
                  setArquivosMesclar((atual) => atual.filter((_, i) => i !== idx))
                }
                aria-label={`Remover ${arq.name}`}
              >
                ×
              </button>
            </span>
          ))}
        </div>
      )}

      <div className="page-organizer__grade">
        {carregandoMiniaturas ? (
          <p className="page-organizer__aviso">Gerando miniaturas das páginas...</p>
        ) : (
          itens.map((item, idx) => (
            <div
              key={`${item.paginaOriginal}-${idx}`}
              className="page-organizer__card"
              draggable
              onDragStart={() => setIdxArrastando(idx)}
              onDragOver={(e) => e.preventDefault()}
              onDrop={() => {
                if (idxArrastando !== null) {
                  moverItem(idxArrastando, idx);
                  setIdxArrastando(null);
                }
              }}
            >
              <div className="page-organizer__thumb-wrap">
                <img
                  src={item.miniaturaUrl}
                  alt={`Miniatura da página ${item.paginaOriginal}`}
                  className="page-organizer__thumb"
                  style={{ transform: `rotate(${item.rotacao}deg)` }}
                />
              </div>

              <span className="page-organizer__rotulo">
                #{idx + 1} (orig. {item.paginaOriginal})
                {item.rotacao ? ` · ${item.rotacao}°` : ''}
              </span>

              <div className="page-organizer__controles">
                <button
                  type="button"
                  className="page-organizer__ctrl"
                  onClick={() => moverItem(idx, idx - 1)}
                  disabled={idx === 0}
                  title="Mover para cima"
                  aria-label="Mover página para cima"
                >
                  <ArrowUp size={12} />
                </button>
                <button
                  type="button"
                  className="page-organizer__ctrl"
                  onClick={() => moverItem(idx, idx + 1)}
                  disabled={idx === itens.length - 1}
                  title="Mover para baixo"
                  aria-label="Mover página para baixo"
                >
                  <ArrowDown size={12} />
                </button>
                <button
                  type="button"
                  className="page-organizer__ctrl"
                  onClick={() => girarItem(idx)}
                  title="Girar 90°"
                  aria-label="Girar página 90 graus"
                >
                  <RotateCw size={12} />
                </button>
                <button
                  type="button"
                  className="page-organizer__ctrl page-organizer__ctrl--perigo"
                  onClick={() => excluirItem(idx)}
                  disabled={itens.length <= 1}
                  title={
                    itens.length <= 1
                      ? 'O documento deve ter pelo menos 1 página'
                      : 'Excluir página'
                  }
                  aria-label="Excluir página"
                >
                  <Trash2 size={12} />
                </button>
              </div>
            </div>
          ))
        )}
      </div>
    </div>
  );
}
