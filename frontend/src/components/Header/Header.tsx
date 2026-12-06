import { FileText } from 'lucide-react';
import './Header.css';

interface HeaderProps {
  /** Indica se o endpoint /api/health respondeu com sucesso */
  apiPronta: boolean;
}

/**
 * Cabeçalho principal do MarkPDF (Tela 1).
 * Exibe a marca da aplicação e o indicador discreto de disponibilidade da API.
 */
export function Header({ apiPronta }: HeaderProps) {
  return (
    <header className="header">
      <div className="header__container">
        <div className="header__marca">
          <span className="header__logo" aria-hidden="true">
            <FileText size={16} />
          </span>
          <span className="header__titulo">MarkPDF</span>
        </div>

        <div
          className={`header__status ${
            apiPronta ? 'header__status--pronta' : 'header__status--verificando'
          }`}
          role="status"
          aria-live="polite"
        >
          <span className="header__ponto" aria-hidden="true" />
          <span>{apiPronta ? 'API Pronta' : 'Acordando API...'}</span>
        </div>
      </div>
    </header>
  );
}
