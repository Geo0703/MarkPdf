import { useEffect, useRef } from 'react';
import { Copy, EyeOff, Lock, Table2 } from 'lucide-react';
import {
  gerarMarkdownLimpoParaCopia,
  type BlocoEditavel,
} from '../../utils/blockMarkdown';
import './MarkdownEditor.css';

interface MarkdownEditorProps {
  /** Lista de blocos limpos (sem comentários HTML <!-- block:... -->) */
  blocos: BlocoEditavel[];
  /** Callback disparado quando o usuário edita o texto de um bloco específico */
  onAlterarBloco: (blocoId: string, novoConteudo: string) => void;
}

/**
 * Bloco editável com textarea autoajustável e ação rápida de tarja definitiva LGPD (`||...||`).
 */
function BlocoTextarea({
  bloco,
  onAlterar,
}: {
  bloco: BlocoEditavel;
  onAlterar: (novoTexto: string) => void;
}) {
  const ref = useRef<HTMLTextAreaElement>(null);

  useEffect(() => {
    const el = ref.current;
    if (!el) return;
    el.style.height = 'auto';
    el.style.height = `${el.scrollHeight}px`;
  }, [bloco.conteudo]);

  /** Envolve o trecho selecionado (ou o bloco inteiro) com sintaxe de tarja LGPD `||...||` (RF-08) */
  const handleAplicarTarjaLgpd = () => {
    if (bloco.readOnly) return;
    const el = ref.current;
    if (!el) return;

    const inicio = el.selectionStart ?? 0;
    const fim = el.selectionEnd ?? 0;

    if (fim > inicio) {
      const antes = bloco.conteudo.slice(0, inicio);
      const selecionado = bloco.conteudo.slice(inicio, fim);
      const depois = bloco.conteudo.slice(fim);
      onAlterar(`${antes}||${selecionado}||${depois}`);
    } else if (bloco.conteudo.trim()) {
      onAlterar(`||${bloco.conteudo.trim()}||`);
    }
  };

  return (
    <div className={`md-editor__bloco ${bloco.readOnly ? 'md-editor__bloco--readonly' : ''}`}>
      <div className="md-editor__bloco-topo">
        <div className="md-editor__bloco-badges">
          {bloco.blockType === 'table' && (
            <span className="md-editor__badge">
              <Table2 size={11} />
              <span>Tabela GFM</span>
            </span>
          )}
          {bloco.readOnly && (
            <span className="md-editor__badge md-editor__badge--readonly">
              <Lock size={11} />
              <span>Somente leitura (layout preservado)</span>
            </span>
          )}
        </div>

        {!bloco.readOnly && (
          <button
            type="button"
            className="md-editor__tarja-btn"
            onClick={handleAplicarTarjaLgpd}
            title="Ocultar trecho selecionado ou bloco com tarja definitiva LGPD (||...||)"
          >
            <EyeOff size={12} />
            <span>Ocultar dado (LGPD)</span>
          </button>
        )}
      </div>

      <textarea
        ref={ref}
        rows={1}
        readOnly={bloco.readOnly}
        className="md-editor__textarea"
        value={bloco.conteudo}
        onChange={(e) => onAlterar(e.target.value)}
        spellCheck={false}
        placeholder="Edite o texto deste bloco..."
      />
    </div>
  );
}

/**
 * Editor Markdown limpo por blocos (sem expor marcações <!-- block:... -->).
 * Suporta edição de tabelas GFM, proteção read-only para tabelas complexas (RF-06)
 * e marcação de tarja definitiva LGPD `||...||` (RF-08).
 */
export function MarkdownEditor({ blocos, onAlterarBloco }: MarkdownEditorProps) {
  const copiarLimpo = () => {
    navigator.clipboard?.writeText(gerarMarkdownLimpoParaCopia(blocos));
  };

  let paginaAnterior = -1;

  return (
    <section className="md-editor" aria-label="Editor de conteúdo Markdown">
      <div className="md-editor__cabecalho">
        <span className="md-editor__titulo">.MD — Editor</span>
        <div className="md-editor__acoes">
          <span className="md-editor__dica-topo">
            Selecione texto e clique em Ocultar (LGPD) para tarjar
          </span>
          <button
            type="button"
            className="md-editor__acao"
            onClick={copiarLimpo}
            title="Copiar Markdown limpo"
            aria-label="Copiar conteúdo Markdown"
          >
            <Copy size={15} />
          </button>
        </div>
      </div>

      <div className="md-editor__lista">
        {blocos.map((bloco) => {
          const mostrarCabecalhoPagina = bloco.page !== paginaAnterior;
          paginaAnterior = bloco.page;

          return (
            <div key={bloco.id}>
              {mostrarCabecalhoPagina && (
                <div className="md-editor__divisor-pagina">Página {bloco.page}</div>
              )}

              <BlocoTextarea
                bloco={bloco}
                onAlterar={(novoTexto) => onAlterarBloco(bloco.id, novoTexto)}
              />
            </div>
          );
        })}
      </div>
    </section>
  );
}
