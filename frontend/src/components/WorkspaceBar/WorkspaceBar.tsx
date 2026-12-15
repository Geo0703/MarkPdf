import {
  ArrowLeft,
  Clock,
  Download,
  FileText,
  GitCompare,
  PenTool,
  Trash2,
} from 'lucide-react';
import type { TemaMarkdownPdf } from '../../db/database';
import './WorkspaceBar.css';

interface WorkspaceBarProps {
  /** Nome do documento em edição */
  filename: string;
  /** Modo de origem do documento (`pdf_patch` ou `markdown_native`) */
  originMode?: 'pdf_patch' | 'markdown_native';
  /** Tema visual ativo quando em modo Markdown → PDF (RF-02) */
  theme?: TemaMarkdownPdf;
  /** Tamanho de página ativo quando em modo Markdown → PDF (RF-02) */
  pageSize?: 'A4' | 'Letter';
  /** Quantidade de blocos alterados em relação ao PDF original (RF-07) */
  totalAlteracoes?: number;
  /** Indica se o auto-save está gravando no IndexedDB */
  salvando: boolean;
  /** Indica se o reprocessamento por OCR está em andamento */
  processandoOcr: boolean;
  /** Mensagem transitória do servidor (ex.: "Acordando servidor...") */
  statusServidor?: string | null;
  /** Volta para a Tela 1 (Upload e Recentes) */
  onVoltar: () => void;
  /** Altera o tema visual do PDF gerado a partir de Markdown (RF-02) */
  onAlterarTheme?: (tema: TemaMarkdownPdf) => void;
  /** Altera o tamanho de página A4/Letter (RF-02) */
  onAlterarPageSize?: (tamanho: 'A4' | 'Letter') => void;
  /** Dispara reprocessamento forçado por OCR no PDF original */
  onReprocessarOcr?: () => void;
  /** Abre o modal avançado de exportação Markdown (.MD / .ZIP) (RF-01) */
  onExportarMarkdown?: () => void;
  /** Abre o comparador visual de alterações (RF-07) */
  onAbrirDiff?: () => void;
  /** Abre o painel lateral de histórico de versões local (RF-07) */
  onAbrirHistorico?: () => void;
  /** Abre o modal de assinatura / inserção de imagem (RF-06) */
  onAbrirAssinatura?: () => void;
  /** Limpa imediatamente o arquivo da RAM do servidor (RF-08) */
  onLimparServidor?: () => void;
}

/**
 * Barra superior da Tela 2 (Workspace), concentrando navegação, seletores de tema (RF-02),
 * status local/servidor, exportação .MD (RF-01), Diff/Versões (RF-07), Assinatura (RF-06)
 * e limpeza imediata do cache no servidor (RF-08).
 */
export function WorkspaceBar({
  filename,
  originMode = 'pdf_patch',
  theme = 'corporativo',
  pageSize = 'A4',
  totalAlteracoes = 0,
  salvando,
  processandoOcr,
  statusServidor,
  onVoltar,
  onAlterarTheme,
  onAlterarPageSize,
  onReprocessarOcr,
  onExportarMarkdown,
  onAbrirDiff,
  onAbrirHistorico,
  onAbrirAssinatura,
  onLimparServidor,
}: WorkspaceBarProps) {
  const textoStatus = statusServidor || (salvando ? 'Salvando...' : 'Salvo no dispositivo');
  const emAndamento = Boolean(statusServidor) || salvando;
  const ehMarkdownNativo = originMode === 'markdown_native';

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

        {ehMarkdownNativo && onAlterarTheme && onAlterarPageSize && (
          <div className="workspace-bar__temas">
            <select
              className="workspace-bar__select"
              value={theme}
              onChange={(e) => onAlterarTheme(e.target.value as TemaMarkdownPdf)}
              aria-label="Selecionar tema do PDF"
            >
              <option value="corporativo">Tema: Corporativo</option>
              <option value="academico">Tema: Acadêmico</option>
              <option value="curriculo">Tema: Currículo</option>
              <option value="tecnico">Tema: Técnico</option>
              <option value="minimalista">Tema: Minimalista</option>
            </select>

            <select
              className="workspace-bar__select"
              value={pageSize}
              onChange={(e) => onAlterarPageSize(e.target.value as 'A4' | 'Letter')}
              aria-label="Selecionar tamanho da página"
            >
              <option value="A4">A4</option>
              <option value="Letter">Letter</option>
            </select>
          </div>
        )}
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

        {onAbrirAssinatura && (
          <button
            type="button"
            className="workspace-bar__ocr"
            onClick={onAbrirAssinatura}
            title="Inserir assinatura desenhada ou imagem sobre o PDF"
          >
            <PenTool size={13} />
            <span>Assinar</span>
          </button>
        )}

        {!ehMarkdownNativo && onAbrirDiff && (
          <button
            type="button"
            className="workspace-bar__ocr"
            onClick={onAbrirDiff}
            title="Ver alterações em relação ao PDF original"
          >
            <GitCompare size={13} />
            <span>
              Alterações{totalAlteracoes > 0 ? ` (${totalAlteracoes})` : ''}
            </span>
          </button>
        )}

        {onAbrirHistorico && (
          <button
            type="button"
            className="workspace-bar__ocr"
            onClick={onAbrirHistorico}
            title="Abrir histórico de versões local"
          >
            <Clock size={13} />
            <span>Versões</span>
          </button>
        )}

        {onExportarMarkdown && (
          <button
            type="button"
            className="workspace-bar__ocr"
            onClick={onExportarMarkdown}
            title="Exportar Markdown limpo (.md ou .zip com imagens)"
          >
            <Download size={13} />
            <span>Exportar .MD</span>
          </button>
        )}

        {!ehMarkdownNativo && onReprocessarOcr && (
          <button
            type="button"
            className="workspace-bar__ocr"
            onClick={onReprocessarOcr}
            disabled={processandoOcr}
          >
            {processandoOcr ? 'OCR...' : 'OCR'}
          </button>
        )}

        {!ehMarkdownNativo && onLimparServidor && (
          <button
            type="button"
            className="workspace-bar__ocr workspace-bar__ocr--privacidade"
            onClick={onLimparServidor}
            title="Remover arquivo da memória RAM do servidor agora (LGPD)"
          >
            <Trash2 size={13} />
            <span>Limpar servidor</span>
          </button>
        )}
      </div>
    </header>
  );
}
