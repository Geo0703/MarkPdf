import { ArrowLeft, Download, FileText } from 'lucide-react';
import './WorkspaceBar.css';

interface WorkspaceBarProps {
  /** Nome do documento em edição */
  filename: string;
  /** Indica se o auto-save está gravando no IndexedDB */
  salvando: boolean;
  /** Indica se o reprocessamento por OCR está em andamento */
  processandoOcr: boolean;
  /** Mensagem transitória do servidor (ex.: "Acordando servidor...") */
  statusServidor?: string | null;
  /** Volta para a Tela 1 (Upload e Recentes) */
  onVoltar: () => void;
  /** Dispara reprocessamento forçado por OCR no PDF original */
  onReprocessarOcr: () => void;
  /** Exporta o conteúdo editado diretamente como arquivo Markdown (.md) */
  onDownloadMarkdown?: () => void;
}

/**
 * Barra superior da Tela 2 (Workspace), exibindo navegação, título,
 * indicador de salvamento local/cold start, exportação .MD e atalho para reprocessar OCR.
 */
export function WorkspaceBar({
  filename,
  salvando,
  processandoOcr,
  statusServidor,
  onVoltar,
  onReprocessarOcr,
  onDownloadMarkdown,
}: WorkspaceBarProps) {
  const textoStatus = statusServidor || (salvando ? 'Salvando...' : 'Salvo no dispositivo');
  const emAndamento = Boolean(statusServidor) || salvando;

  return (
    <header className="workspace-bar">
      <div className="workspace-bar__esquerda">
        <button type="button" className="workspace-bar__voltar" onClick={onVoltar}>
          <ArrowLeft size={16} />
          <span>Recentes</span>
        </button>

        <div className="workspace-bar__arquivo" title={filename}>
          <FileText size={16} aria-hidden="true" />
          <span>{filename}</span>
        </div>
      </div>

      <div className="workspace-bar__direita">
        <span className="workspace-bar__status" role="status">
          <span
            className={`workspace-bar__ponto ${
              emAndamento ? 'workspace-bar__ponto--salvando' : ''
            }`}
            aria-hidden="true"
          />
          {textoStatus}
        </span>

        {onDownloadMarkdown && (
          <button
            type="button"
            className="workspace-bar__ocr workspace-bar__ocr--md"
            onClick={onDownloadMarkdown}
            title="Baixar o documento convertido em Markdown (.md)"
          >
            <Download size={14} aria-hidden="true" />
            <span>Baixar .MD</span>
          </button>
        )}

        <button
          type="button"
          className="workspace-bar__ocr"
          onClick={onReprocessarOcr}
          disabled={processandoOcr}
        >
          {processandoOcr ? 'Processando OCR...' : 'Reprocessar OCR'}
        </button>
      </div>
    </header>
  );
}
