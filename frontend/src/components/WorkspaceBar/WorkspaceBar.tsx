import { ArrowLeft, FileText } from 'lucide-react';
import './WorkspaceBar.css';

interface WorkspaceBarProps {
  /** Nome do documento em edição */
  filename: string;
  /** Indica se o auto-save está gravando no IndexedDB */
  salvando: boolean;
  /** Indica se o reprocessamento por OCR está em andamento */
  processandoOcr: boolean;
  /** Volta para a Tela 1 (Upload e Recentes) */
  onVoltar: () => void;
  /** Dispara reprocessamento forçado por OCR no PDF original */
  onReprocessarOcr: () => void;
}

/**
 * Barra superior da Tela 2 (Workspace), exibindo navegação, título,
 * indicador de salvamento local e atalho para reprocessar OCR.
 */
export function WorkspaceBar({
  filename,
  salvando,
  processandoOcr,
  onVoltar,
  onReprocessarOcr,
}: WorkspaceBarProps) {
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
              salvando ? 'workspace-bar__ponto--salvando' : ''
            }`}
            aria-hidden="true"
          />
          {salvando ? 'Salvando...' : 'Salvo no dispositivo'}
        </span>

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
