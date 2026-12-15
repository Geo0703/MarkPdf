import { useState } from 'react';
import { AlertTriangle, Download, Lock, ShieldCheck, X } from 'lucide-react';
import type { SecurityOptions } from '../../services/api';
import './DownloadSecurityModal.css';

interface DownloadSecurityModalProps {
  /** Quantidade de trechos marcados com `||...||` (tarja definitiva LGPD — RN-08.4) */
  totalTarjasLgpd: number;
  /** Indica se a exportação está em andamento */
  exportando: boolean;
  /** Confirma e dispara o download final com opções opcionais de senha AES-256 */
  onConfirmarDownload: (security?: SecurityOptions) => Promise<void>;
  /** Fecha o modal */
  onFechar: () => void;
}

/**
 * Modal de confirmação de download com privacidade ativa (RF-08 — Metodologia BEM `.security-modal`).
 * - Exibe aviso visual quando há tarjas definitivas LGPD (`||...||`) (RN-08.4).
 * - Permite proteger o PDF exportado com senha AES-256 (nunca persistida — RN-08.2/08.3).
 */
export function DownloadSecurityModal({
  totalTarjasLgpd,
  exportando,
  onConfirmarDownload,
  onFechar,
}: DownloadSecurityModalProps) {
  const [protegerComSenha, setProtegerComSenha] = useState(false);
  const [senha, setSenha] = useState('');
  const [confirmacao, setConfirmacao] = useState('');
  const [permitirImpressao, setPermitirImpressao] = useState(true);
  const [permitirCopia, setPermitirCopia] = useState(true);
  const [erro, setErro] = useState<string | null>(null);

  const handleConfirmar = async () => {
    setErro(null);
    if (protegerComSenha) {
      if (senha.length < 4) {
        setErro('A senha deve ter pelo menos 4 caracteres (RN-08.3).');
        return;
      }
      if (senha !== confirmacao) {
        setErro('As senhas informadas não coincidem.');
        return;
      }
      await onConfirmarDownload({
        user_password: senha,
        allow_print: permitirImpressao,
        allow_copy: permitirCopia,
      });
      return;
    }

    await onConfirmarDownload(undefined);
  };

  return (
    <div className="security-modal" role="dialog" aria-modal="true" aria-label="Opções de exportação do PDF">
      <div className="security-modal__caixa">
        <header className="security-modal__cabecalho">
          <div className="security-modal__titulo-grupo">
            <ShieldCheck size={18} />
            <h2 className="security-modal__titulo">Exportar PDF Final</h2>
          </div>
          <button
            type="button"
            className="security-modal__fechar"
            onClick={onFechar}
            aria-label="Fechar"
          >
            <X size={18} />
          </button>
        </header>

        <div className="security-modal__corpo">
          {totalTarjasLgpd > 0 && (
            <div className="security-modal__alerta-lgpd" role="alert">
              <AlertTriangle size={18} />
              <div>
                <strong>
                  {totalTarjasLgpd}{' '}
                  {totalTarjasLgpd === 1
                    ? 'trecho será ocultado permanentemente (LGPD)'
                    : 'trechos serão ocultados permanentemente (LGPD)'}
                </strong>
                <p>
                  Os dados entre <code>||...||</code> serão removidos fisicamente da camada de texto
                  do arquivo exportado. Seu PDF original local permanece intacto no dispositivo.
                </p>
              </div>
            </div>
          )}

          <label className="security-modal__toggle">
            <input
              type="checkbox"
              checked={protegerComSenha}
              onChange={(e) => {
                setProtegerComSenha(e.target.checked);
                setErro(null);
              }}
            />
            <Lock size={15} />
            <span>Proteger PDF exportado com senha (AES-256)</span>
          </label>

          {protegerComSenha && (
            <div className="security-modal__form-senha">
              <label className="security-modal__campo">
                <span>Senha (mín. 4 caracteres):</span>
                <input
                  type="password"
                  className="security-modal__input"
                  value={senha}
                  onChange={(e) => setSenha(e.target.value)}
                  autoComplete="new-password"
                />
              </label>

              <label className="security-modal__campo">
                <span>Confirmar senha:</span>
                <input
                  type="password"
                  className="security-modal__input"
                  value={confirmacao}
                  onChange={(e) => setConfirmacao(e.target.value)}
                  autoComplete="new-password"
                />
              </label>

              <div className="security-modal__permissoes">
                <label className="security-modal__check">
                  <input
                    type="checkbox"
                    checked={permitirImpressao}
                    onChange={(e) => setPermitirImpressao(e.target.checked)}
                  />
                  <span>Permitir impressão</span>
                </label>
                <label className="security-modal__check">
                  <input
                    type="checkbox"
                    checked={permitirCopia}
                    onChange={(e) => setPermitirCopia(e.target.checked)}
                  />
                  <span>Permitir cópia de texto</span>
                </label>
              </div>

              <p className="security-modal__nota">
                A senha nunca é salva no navegador nem nos logs do servidor.
              </p>
            </div>
          )}

          {erro && <p className="security-modal__erro">{erro}</p>}
        </div>

        <footer className="security-modal__rodape">
          <button
            type="button"
            className="security-modal__botao security-modal__botao--secundario"
            onClick={onFechar}
            disabled={exportando}
          >
            Cancelar
          </button>
          <button
            type="button"
            className="security-modal__botao security-modal__botao--primario"
            onClick={handleConfirmar}
            disabled={exportando}
          >
            <Download size={15} />
            <span>{exportando ? 'GERANDO PDF...' : 'BAIXAR PDF'}</span>
          </button>
        </footer>
      </div>
    </div>
  );
}
