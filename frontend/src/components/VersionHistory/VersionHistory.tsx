import { useState } from 'react';
import { BookmarkPlus, Clock, RotateCcw, Trash2, X } from 'lucide-react';
import type { SnapshotLocal } from '../../db/database';
import './VersionHistory.css';

interface VersionHistoryProps {
  /** Lista de snapshots locais ordenados do mais recente ao mais antigo */
  snapshots: SnapshotLocal[];
  /** Cria um marco manual com rótulo definido pelo usuário */
  onSalvarMarco: (label: string) => Promise<void>;
  /** Restaura o documento para o snapshot selecionado */
  onRestaurar: (snapshot: SnapshotLocal) => void;
  /** Exclui um snapshot individual */
  onExcluir: (snapshotId: string) => Promise<void>;
  /** Fecha o painel lateral */
  onFechar: () => void;
}

/**
 * Painel lateral de histórico de versões local (RF-07 — Metodologia BEM `.version-history`).
 * Lista snapshots automáticos (a cada 5 min / pré-destrutivos) e marcos manuais no IndexedDB.
 */
export function VersionHistory({
  snapshots,
  onSalvarMarco,
  onRestaurar,
  onExcluir,
  onFechar,
}: VersionHistoryProps) {
  const [rotulo, setRotulo] = useState('');
  const [salvando, setSalvando] = useState(false);

  const handleCriarMarco = async () => {
    setSalvando(true);
    try {
      await onSalvarMarco(rotulo.trim() || 'Marco manual');
      setRotulo('');
    } finally {
      setSalvando(false);
    }
  };

  return (
    <aside className="version-history" aria-label="Histórico de versões local">
      <div className="version-history__painel">
        <header className="version-history__cabecalho">
          <div className="version-history__titulo-grupo">
            <Clock size={16} />
            <h2 className="version-history__titulo">Histórico de Versões</h2>
          </div>
          <button
            type="button"
            className="version-history__fechar"
            onClick={onFechar}
            aria-label="Fechar histórico"
          >
            <X size={18} />
          </button>
        </header>

        <div className="version-history__novo-marco">
          <input
            type="text"
            className="version-history__input"
            placeholder="Nome do marco (ex.: Antes da revisão)"
            value={rotulo}
            onChange={(e) => setRotulo(e.target.value)}
            maxLength={60}
          />
          <button
            type="button"
            className="version-history__salvar"
            onClick={handleCriarMarco}
            disabled={salvando}
          >
            <BookmarkPlus size={15} />
            <span>Salvar marco</span>
          </button>
        </div>

        <div className="version-history__lista">
          {snapshots.length === 0 ? (
            <p className="version-history__vazio">
              Nenhuma versão salva ainda. Snapshots automáticos são gravados a cada 5 minutos de
              edição ou antes de alterar páginas.
            </p>
          ) : (
            snapshots.map((snap) => (
              <div key={snap.id} className="version-history__item">
                <div className="version-history__item-info">
                  <span
                    className={`version-history__tipo ${
                      snap.isManual ? 'version-history__tipo--manual' : ''
                    }`}
                  >
                    {snap.isManual ? 'Marco manual' : 'Automático'}
                  </span>
                  <strong className="version-history__rotulo">{snap.label}</strong>
                  <time className="version-history__data">
                    {new Date(snap.createdAt).toLocaleString('pt-BR')}
                  </time>
                </div>

                <div className="version-history__item-acoes">
                  <button
                    type="button"
                    className="version-history__acao"
                    onClick={() => onRestaurar(snap)}
                  >
                    <RotateCcw size={13} />
                    <span>Restaurar</span>
                  </button>
                  <button
                    type="button"
                    className="version-history__acao version-history__acao--perigo"
                    onClick={() => onExcluir(snap.id)}
                    aria-label="Excluir snapshot"
                  >
                    <Trash2 size={13} />
                  </button>
                </div>
              </div>
            ))
          )}
        </div>
      </div>
    </aside>
  );
}
