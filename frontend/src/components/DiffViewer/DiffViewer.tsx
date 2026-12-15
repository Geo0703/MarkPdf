import { RotateCcw, X } from 'lucide-react';
import type { DiffBloco } from '../../utils/textDiff';
import './DiffViewer.css';

interface DiffViewerProps {
  /** Lista de blocos que sofreram alterações em relação ao PDF original */
  diffs: DiffBloco[];
  /** Reverte um único bloco para seu `original_markdown` (RN-07.3) */
  onReverterBloco: (blocoId: string, textoOriginal: string) => void;
  /** Fecha o comparador visual */
  onFechar: () => void;
}

/**
 * Comparador visual de alterações 100% client-side (RF-07 — Metodologia BEM `.diff-viewer`).
 * Destaca adições em verde, remoções em vermelho e permite reverter blocos individualmente.
 */
export function DiffViewer({ diffs, onReverterBloco, onFechar }: DiffViewerProps) {
  return (
    <div className="diff-viewer" role="dialog" aria-modal="true" aria-label="Alterações no documento">
      <div className="diff-viewer__caixa">
        <header className="diff-viewer__cabecalho">
          <div>
            <h2 className="diff-viewer__titulo">Alterações em relação ao PDF original</h2>
            <p className="diff-viewer__subtitulo">
              {diffs.length === 0
                ? 'Nenhuma alteração pendente.'
                : `${diffs.length} ${diffs.length === 1 ? 'bloco modificado' : 'blocos modificados'}`}
            </p>
          </div>
          <button
            type="button"
            className="diff-viewer__fechar"
            onClick={onFechar}
            aria-label="Fechar comparador"
          >
            <X size={18} />
          </button>
        </header>

        <div className="diff-viewer__lista">
          {diffs.length === 0 ? (
            <p className="diff-viewer__vazio">
              O conteúdo atual está idêntico ao texto extraído do PDF original.
            </p>
          ) : (
            diffs.map((item) => (
              <article key={item.blocoId} className="diff-viewer__item">
                <div className="diff-viewer__item-topo">
                  <span className="diff-viewer__badge">
                    Página {item.page} · {item.blocoId}
                  </span>
                  <button
                    type="button"
                    className="diff-viewer__reverter"
                    onClick={() => onReverterBloco(item.blocoId, item.original)}
                  >
                    <RotateCcw size={13} />
                    <span>Reverter bloco</span>
                  </button>
                </div>

                <div className="diff-viewer__conteudo">
                  {item.segmentos.map((seg, idx) => {
                    if (seg.tipo === 'adicionado') {
                      return (
                        <ins key={idx} className="diff-viewer__seg diff-viewer__seg--adicionado">
                          {seg.texto}
                        </ins>
                      );
                    }
                    if (seg.tipo === 'removido') {
                      return (
                        <del key={idx} className="diff-viewer__seg diff-viewer__seg--removido">
                          {seg.texto}
                        </del>
                      );
                    }
                    return (
                      <span key={idx} className="diff-viewer__seg">
                        {seg.texto}
                      </span>
                    );
                  })}
                </div>
              </article>
            ))
          )}
        </div>
      </div>
    </div>
  );
}
