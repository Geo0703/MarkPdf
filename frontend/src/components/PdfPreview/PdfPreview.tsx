import { useMemo, useState } from 'react';
import ReactMarkdown from 'react-markdown';
import remarkGfm from 'remark-gfm';
import { Minus, Plus } from 'lucide-react';
import type { AssetLocal } from '../../db/database';
import './PdfPreview.css';

interface PdfPreviewProps {
  /** Conteúdo Markdown que será renderizado em folha A4 */
  markdown: string;
  /** Imagens extraídas do PDF para resolver referências asset://img-N */
  assets: AssetLocal[];
}

/**
 * Painel de pré-visualização em tempo real (.PDF), renderizando o Markdown
 * em uma folha A4 e substituindo referências `asset://` pelas imagens do IndexedDB.
 */
export function PdfPreview({ markdown, assets }: PdfPreviewProps) {
  const [zoom, setZoom] = useState(100);

  /** Mapa rápido assetId → Data URI para resolver imagens sem custo de busca */
  const mapaAssets = useMemo(() => {
    const mapa = new Map<string, string>();
    for (const asset of assets) {
      mapa.set(asset.assetId, `data:${asset.mimeType};base64,${asset.dataBase64}`);
    }
    return mapa;
  }, [assets]);

  /** Resolve URLs internas asset://img-N para Data URIs exibíveis no navegador */
  const resolverUrlImagem = (url: string): string => {
    if (url.startsWith('asset://')) {
      const assetId = url.replace('asset://', '');
      return mapaAssets.get(assetId) ?? '';
    }
    return url;
  };

  return (
    <section className="pdf-preview" aria-label="Pré-visualização do documento PDF">
      <div className="pdf-preview__cabecalho">
        <span className="pdf-preview__titulo">.PDF — Preview em tempo real</span>
        <div className="pdf-preview__zoom">
          <button
            type="button"
            className="pdf-preview__zoom-btn"
            onClick={() => setZoom((z) => Math.max(70, z - 10))}
            aria-label="Diminuir zoom"
          >
            <Minus size={14} />
          </button>
          <span className="pdf-preview__zoom-valor">{zoom}%</span>
          <button
            type="button"
            className="pdf-preview__zoom-btn"
            onClick={() => setZoom((z) => Math.min(130, z + 10))}
            aria-label="Aumentar zoom"
          >
            <Plus size={14} />
          </button>
        </div>
      </div>

      <div className="pdf-preview__viewport">
        <article
          className="pdf-preview__folha"
          style={{ transform: `scale(${zoom / 100})` }}
        >
          <ReactMarkdown
            remarkPlugins={[remarkGfm]}
            urlTransform={resolverUrlImagem}
          >
            {markdown}
          </ReactMarkdown>
        </article>
      </div>
    </section>
  );
}
