import { useEffect, useState } from 'react';
import { ExternalLink, Loader2, RefreshCw } from 'lucide-react';
import './PdfPreview.css';

interface PdfPreviewProps {
  /** Blob do PDF atual (original ao abrir, ou já com o Patching In-Place aplicado) */
  pdfBlob: Blob | null;
  /** Indica se o back-end está renderizando a versão atualizada do PDF */
  atualizando: boolean;
  /** Permite forçar a atualização imediata do visor PDF */
  onAtualizarAgora: () => void;
}

/**
 * Visor do PDF real renderizado em tempo real.
 * Exibe diretamente o arquivo PDF com as alterações já aplicadas na diagramação original.
 */
export function PdfPreview({ pdfBlob, atualizando, onAtualizarAgora }: PdfPreviewProps) {
  const [pdfUrl, setPdfUrl] = useState<string | null>(null);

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

  return (
    <section className="pdf-preview" aria-label="Visor do PDF renderizado">
      <div className="pdf-preview__cabecalho">
        <span className="pdf-preview__titulo">.PDF — Visualização real</span>

        <div className="pdf-preview__controles">
          {atualizando && (
            <span className="pdf-preview__status" role="status">
              <Loader2 size={14} />
              <span>Renderizando...</span>
            </span>
          )}

          <button
            type="button"
            className="pdf-preview__botao"
            onClick={onAtualizarAgora}
            disabled={atualizando}
            title="Atualizar visualização do PDF"
          >
            <RefreshCw size={13} />
            <span>Atualizar</span>
          </button>

          {pdfUrl && (
            <a
              href={pdfUrl}
              target="_blank"
              rel="noopener noreferrer"
              className="pdf-preview__botao"
              title="Abrir PDF em nova aba (útil no celular)"
            >
              <ExternalLink size={13} />
              <span>Abrir</span>
            </a>
          )}
        </div>
      </div>

      <div className="pdf-preview__viewport">
        {pdfUrl ? (
          <iframe
            key={pdfUrl}
            src={`${pdfUrl}#navpanes=0`}
            title="Pré-visualização do PDF editado"
            className="pdf-preview__iframe"
          />
        ) : (
          <p className="pdf-preview__aviso">Carregando visualização do PDF...</p>
        )}
      </div>
    </section>
  );
}
