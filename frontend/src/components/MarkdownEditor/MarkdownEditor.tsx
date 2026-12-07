import { useEffect, useRef } from "react";
import { Copy } from "lucide-react";
import {
  gerarMarkdownLimpoParaCopia,
  type BlocoEditavel,
} from "../../utils/blockMarkdown";
import "./MarkdownEditor.css";

interface MarkdownEditorProps {
  /** Lista de blocos limpos (sem comentários HTML <!-- block:... -->) */
  blocos: BlocoEditavel[];
  /** Callback disparado quando o usuário edita o texto de um bloco específico */
  onAlterarBloco: (blocoId: string, novoConteudo: string) => void;
}

/**
 * Textarea que ajusta automaticamente sua altura conforme o texto do bloco,
 * eliminando barras de rolagem duplicadas dentro do editor.
 */
function AutoResizeTextarea({
  valor,
  onChange,
}: {
  valor: string;
  onChange: (novoTexto: string) => void;
}) {
  const ref = useRef<HTMLTextAreaElement>(null);

  useEffect(() => {
    const el = ref.current;
    if (!el) return;
    el.style.height = "auto";
    el.style.height = `${el.scrollHeight}px`;
  }, [valor]);

  return (
    <textarea
      ref={ref}
      rows={1}
      className="md-editor__textarea"
      value={valor}
      onChange={(e) => onChange(e.target.value)}
      spellCheck={false}
      placeholder="Edite o texto deste bloco..."
    />
  );
}

/**
 * Editor Markdown limpo por blocos (sem expor marcações <!-- block:... -->).
 * Organiza os parágrafos por página para edição direta e segura.
 */
export function MarkdownEditor({
  blocos,
  onAlterarBloco,
}: MarkdownEditorProps) {
  const copiarLimpo = () => {
    navigator.clipboard?.writeText(gerarMarkdownLimpoParaCopia(blocos));
  };

  let paginaAnterior = -1;

  return (
    <section className="md-editor" aria-label="Editor de conteúdo Markdown">
      <div className="md-editor__cabecalho">
        <span className="md-editor__titulo">.MD — Editor</span>
        <div className="md-editor__acoes">
          <span className="md-editor__dica-topo">Edite qualquer bloco</span>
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
                <div className="md-editor__divisor-pagina">
                  Página {bloco.page}
                </div>
              )}

              <div className="md-editor__bloco">
                <AutoResizeTextarea
                  valor={bloco.conteudo}
                  onChange={(novoTexto) => onAlterarBloco(bloco.id, novoTexto)}
                />
              </div>
            </div>
          );
        })}
      </div>
    </section>
  );
}
