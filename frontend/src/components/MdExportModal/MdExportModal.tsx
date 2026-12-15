import { useState } from 'react';
import { Archive, Check, Copy, Download, Eye, FileCode, X } from 'lucide-react';
import ReactMarkdown from 'react-markdown';
import remarkGfm from 'remark-gfm';
import type { PdfToMarkdownResponse } from '../../services/api';
import './MdExportModal.css';

interface MdExportModalProps {
  /** Resultado da conversão PDF → Markdown retornado pela API ou gerado do editor */
  resultado: PdfToMarkdownResponse;
  /** Indica se a geração do pacote .ZIP está em andamento */
  gerandoZip?: boolean;
  /** Fecha o modal */
  onFechar: () => void;
  /** Dispara o download do arquivo .MD limpo */
  onBaixarMd: () => void;
  /** Dispara o download do pacote .ZIP contendo o .MD e as imagens extraídas */
  onBaixarZip?: () => void;
}

/**
 * Modal de exportação PDF → Markdown (RF-01 — Metodologia BEM `.md-export-modal`).
 * Exibe abas Código .MD / Prévia Renderizada, contador estimado de tokens,
 * cópia com 1 clique e download .MD ou .ZIP com imagens.
 */
export function MdExportModal({
  resultado,
  gerandoZip = false,
  onFechar,
  onBaixarMd,
  onBaixarZip,
}: MdExportModalProps) {
  const [abaAtiva, setAbaAtiva] = useState<'codigo' | 'previa'>('codigo');
  const [copiado, setCopiado] = useState(false);

  const handleCopiar = async () => {
    await navigator.clipboard?.writeText(resultado.markdown);
    setCopiado(true);
    setTimeout(() => setCopiado(false), 1800);
  };

  return (
    <div className="md-export-modal" role="dialog" aria-modal="true" aria-label="Exportar Markdown">
      <div className="md-export-modal__caixa">
        <header className="md-export-modal__cabecalho">
          <div>
            <h2 className="md-export-modal__titulo">Exportar Markdown (.MD)</h2>
            <p className="md-export-modal__subtitulo">{resultado.filename}</p>
          </div>
          <button
            type="button"
            className="md-export-modal__fechar"
            onClick={onFechar}
            aria-label="Fechar modal"
          >
            <X size={18} />
          </button>
        </header>

        <div className="md-export-modal__barra">
          <div className="md-export-modal__abas" role="tablist">
            <button
              type="button"
              role="tab"
              aria-selected={abaAtiva === 'codigo'}
              className={`md-export-modal__aba ${
                abaAtiva === 'codigo' ? 'md-export-modal__aba--ativa' : ''
              }`}
              onClick={() => setAbaAtiva('codigo')}
            >
              <FileCode size={14} />
              <span>Código .MD</span>
            </button>
            <button
              type="button"
              role="tab"
              aria-selected={abaAtiva === 'previa'}
              className={`md-export-modal__aba ${
                abaAtiva === 'previa' ? 'md-export-modal__aba--ativa' : ''
              }`}
              onClick={() => setAbaAtiva('previa')}
            >
              <Eye size={14} />
              <span>Prévia Renderizada</span>
            </button>
          </div>

          <div className="md-export-modal__metricas">
            <span className="md-export-modal__badge">
              {resultado.stats.words.toLocaleString('pt-BR')} palavras
            </span>
            <span className="md-export-modal__badge md-export-modal__badge--tokens">
              ~{resultado.stats.estimated_tokens.toLocaleString('pt-BR')} tokens
            </span>
            <span className="md-export-modal__badge">
              {resultado.extraction_mode === 'hybrid'
                ? 'Híbrido (Texto + OCR)'
                : resultado.extraction_mode === 'ocr'
                  ? 'OCR'
                  : 'Texto nativo'}
            </span>
          </div>
        </div>

        <div className="md-export-modal__corpo">
          {abaAtiva === 'codigo' ? (
            <pre className="md-export-modal__codigo">{resultado.markdown}</pre>
          ) : (
            <div className="md-export-modal__previa">
              <ReactMarkdown remarkPlugins={[remarkGfm]}>{resultado.markdown}</ReactMarkdown>
            </div>
          )}
        </div>

        <footer className="md-export-modal__rodape">
          <button
            type="button"
            className="md-export-modal__botao md-export-modal__botao--secundario"
            onClick={handleCopiar}
          >
            {copiado ? <Check size={15} /> : <Copy size={15} />}
            <span>{copiado ? 'Copiado!' : 'Copiar Markdown'}</span>
          </button>

          <div className="md-export-modal__acoes-download">
            {onBaixarZip && (
              <button
                type="button"
                className="md-export-modal__botao md-export-modal__botao--secundario"
                onClick={onBaixarZip}
                disabled={gerandoZip}
              >
                <Archive size={15} />
                <span>{gerandoZip ? 'Gerando .ZIP...' : 'Baixar .ZIP (c/ imagens)'}</span>
              </button>
            )}
            <button
              type="button"
              className="md-export-modal__botao md-export-modal__botao--primario"
              onClick={onBaixarMd}
            >
              <Download size={15} />
              <span>Baixar .MD</span>
            </button>
          </div>
        </footer>
      </div>
    </div>
  );
}
