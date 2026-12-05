import { Download, FileText, Pencil, Trash2 } from 'lucide-react';
import type { DocumentoLocal } from '../../db/database';
import './RecentList.css';

interface RecentListProps {
  /** Lista de documentos lidos do IndexedDB */
  documentos: DocumentoLocal[];
  /** Abre o documento selecionado na Tela 2 (Editor + Preview) */
  onEditar: (docId: string) => void;
  /** Dispara o download do PDF salvo no histórico */
  onBaixar: (documento: DocumentoLocal) => void;
  /** Exclui o documento e seus assets do IndexedDB */
  onExcluir: (docId: string) => void;
}

/** Formata timestamp para o padrão brasileiro curto exibido no protótipo (ex: 05/12 às 00:10) */
function formatarDataHora(timestamp: number): string {
  const data = new Date(timestamp);
  const diaMes = data.toLocaleDateString('pt-BR', { day: '2-digit', month: '2-digit' });
  const horaMin = data.toLocaleTimeString('pt-BR', { hour: '2-digit', minute: '2-digit' });
  return `${diaMes} às ${horaMin}`;
}

/**
 * Lista de documentos recentes persistidos no IndexedDB.
 * Permite reabrir para edição, baixar novamente ou excluir cada arquivo.
 */
export function RecentList({ documentos, onEditar, onBaixar, onExcluir }: RecentListProps) {
  return (
    <section className="recent-list" aria-labelledby="titulo-recentes">
      <h2 id="titulo-recentes" className="recent-list__titulo">
        Recentes:
      </h2>

      {documentos.length === 0 ? (
        <p className="recent-list__vazio">
          Nenhum PDF editado ainda. Faça o upload do seu primeiro arquivo acima.
        </p>
      ) : (
        <ul className="recent-list__itens">
          {documentos.map((doc) => {
            const usouOcr = doc.extractionMode === 'ocr' || doc.extractionMode === 'hybrid';

            return (
              <li key={doc.id} className="recent-list__item">
                <div className="recent-list__info">
                  <FileText size={18} className="recent-list__icone" aria-hidden="true" />
                  <span className="recent-list__nome" title={doc.filename}>
                    {doc.filename}
                  </span>
                  <span
                    className={`recent-list__badge ${
                      usouOcr ? 'recent-list__badge--ocr' : 'recent-list__badge--texto'
                    }`}
                  >
                    {usouOcr ? 'OCR' : 'Texto'}
                  </span>
                </div>

                <span className="recent-list__data">{formatarDataHora(doc.updatedAt)}</span>

                <div className="recent-list__acoes">
                  <button
                    type="button"
                    className="recent-list__acao"
                    onClick={() => onEditar(doc.id)}
                    title="Editar em Markdown"
                    aria-label={`Editar ${doc.filename}`}
                  >
                    <Pencil size={17} />
                  </button>

                  <button
                    type="button"
                    className="recent-list__acao"
                    onClick={() => onBaixar(doc)}
                    title="Baixar PDF"
                    aria-label={`Baixar ${doc.filename}`}
                  >
                    <Download size={17} />
                  </button>

                  <button
                    type="button"
                    className="recent-list__acao recent-list__acao--excluir"
                    onClick={() => onExcluir(doc.id)}
                    title="Excluir do histórico"
                    aria-label={`Excluir ${doc.filename}`}
                  >
                    <Trash2 size={17} />
                  </button>
                </div>
              </li>
            );
          })}
        </ul>
      )}
    </section>
  );
}
