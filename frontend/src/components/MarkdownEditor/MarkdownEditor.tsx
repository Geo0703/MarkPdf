import { useRef } from 'react';
import { Copy } from 'lucide-react';
import './MarkdownEditor.css';

interface MarkdownEditorProps {
  /** Texto Markdown atual do documento */
  valor: string;
  /** Callback acionado a cada edição do usuário */
  onChange: (novoTexto: string) => void;
}

/**
 * Painel de edição Markdown (.MD) com numeração de linhas sincronizada na rolagem.
 */
export function MarkdownEditor({ valor, onChange }: MarkdownEditorProps) {
  const gutterRef = useRef<HTMLDivElement>(null);
  const totalLinhas = Math.max(valor.split('\n').length, 15);

  /** Mantém a coluna de números de linha alinhada ao scroll do textarea */
  const sincronizarScroll = (scrollTop: number) => {
    if (gutterRef.current) {
      gutterRef.current.scrollTop = scrollTop;
    }
  };

  /** Copia o conteúdo Markdown para a área de transferência */
  const copiarMarkdown = () => {
    navigator.clipboard?.writeText(valor);
  };

  return (
    <section className="md-editor" aria-label="Editor de conteúdo Markdown">
      <div className="md-editor__cabecalho">
        <span className="md-editor__titulo">.MD — Editor</span>
        <div className="md-editor__acoes">
          <button
            type="button"
            className="md-editor__acao"
            onClick={copiarMarkdown}
            title="Copiar Markdown"
            aria-label="Copiar conteúdo Markdown"
          >
            <Copy size={15} />
          </button>
        </div>
      </div>

      <div className="md-editor__corpo">
        <div ref={gutterRef} className="md-editor__linhas" aria-hidden="true">
          {Array.from({ length: totalLinhas }, (_, i) => (
            <div key={i + 1}>{i + 1}</div>
          ))}
        </div>

        <textarea
          className="md-editor__textarea"
          value={valor}
          onChange={(e) => onChange(e.target.value)}
          onScroll={(e) => sincronizarScroll(e.currentTarget.scrollTop)}
          spellCheck={false}
          placeholder="Digite ou edite o conteúdo em Markdown..."
        />
      </div>
    </section>
  );
}
