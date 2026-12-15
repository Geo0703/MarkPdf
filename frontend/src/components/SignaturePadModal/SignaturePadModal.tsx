import { useRef, useState } from 'react';
import { Eraser, ImagePlus, PenTool, X } from 'lucide-react';
import type { OverlayItem } from '../../db/database';
import './SignaturePadModal.css';

interface SignaturePadModalProps {
  /** Total de páginas do documento para permitir escolher a página destino */
  totalPaginas: number;
  /** Callback acionado com o novo overlay pronto para ser posicionado no PDF */
  onAdicionarOverlay: (overlay: OverlayItem) => void;
  /** Fecha o modal */
  onFechar: () => void;
}

const LIMITE_IMAGEM_BYTES = 2 * 1024 * 1024; // 2 MB (RN-06.2)

/**
 * Modal de assinatura manuscrita em canvas transparente PNG (mouse + toque) e
 * upload de imagem/logotipo (RF-06 — Metodologia BEM `.signature-pad`).
 */
export function SignaturePadModal({
  totalPaginas,
  onAdicionarOverlay,
  onFechar,
}: SignaturePadModalProps) {
  const [aba, setAba] = useState<'assinar' | 'imagem'>('assinar');
  const [corCaneta, setCorCaneta] = useState<'#0f172a' | '#1d4ed8'>('#0f172a');
  const [paginaDestino, setPaginaDestino] = useState<number>(1);
  const [desenhando, setDesenhando] = useState(false);
  const [temTraco, setTemTraco] = useState(false);
  const [erroUpload, setErroUpload] = useState<string | null>(null);
  const [previewUpload, setPreviewUpload] = useState<{
    dataBase64: string;
    mimeType: 'image/png' | 'image/jpeg';
  } | null>(null);

  const canvasRef = useRef<HTMLCanvasElement | null>(null);

  const obterCoordenadas = (e: React.PointerEvent<HTMLCanvasElement>) => {
    const canvas = canvasRef.current!;
    const rect = canvas.getBoundingClientRect();
    const escalaX = canvas.width / rect.width;
    const escalaY = canvas.height / rect.height;
    return {
      x: (e.clientX - rect.left) * escalaX,
      y: (e.clientY - rect.top) * escalaY,
    };
  };

  const iniciarTraco = (e: React.PointerEvent<HTMLCanvasElement>) => {
    const canvas = canvasRef.current;
    const ctx = canvas?.getContext('2d');
    if (!canvas || !ctx) return;

    canvas.setPointerCapture(e.pointerId);
    const { x, y } = obterCoordenadas(e);
    ctx.beginPath();
    ctx.moveTo(x, y);
    ctx.strokeStyle = corCaneta;
    ctx.lineWidth = 3;
    ctx.lineCap = 'round';
    ctx.lineJoin = 'round';
    setDesenhando(true);
    setTemTraco(true);
  };

  const moverTraco = (e: React.PointerEvent<HTMLCanvasElement>) => {
    if (!desenhando) return;
    const ctx = canvasRef.current?.getContext('2d');
    if (!ctx) return;
    const { x, y } = obterCoordenadas(e);
    ctx.lineTo(x, y);
    ctx.stroke();
  };

  const finalizarTraco = () => {
    setDesenhando(false);
  };

  const limparCanvas = () => {
    const canvas = canvasRef.current;
    const ctx = canvas?.getContext('2d');
    if (!canvas || !ctx) return;
    ctx.clearRect(0, 0, canvas.width, canvas.height);
    setTemTraco(false);
  };

  const handleSelecionarImagem = (arquivo: File | undefined) => {
    setErroUpload(null);
    if (!arquivo) return;
    if (arquivo.type !== 'image/png' && arquivo.type !== 'image/jpeg') {
      setErroUpload('Envie apenas imagens PNG ou JPEG (RN-06.2).');
      return;
    }
    if (arquivo.size > LIMITE_IMAGEM_BYTES) {
      setErroUpload('A imagem excede o limite de 2 MB.');
      return;
    }

    const reader = new FileReader();
    reader.onloadend = () => {
      const res = typeof reader.result === 'string' ? reader.result : '';
      const base64 = res.includes(',') ? res.split(',')[1] : res;
      setPreviewUpload({
        dataBase64: base64,
        mimeType: arquivo.type as 'image/png' | 'image/jpeg',
      });
    };
    reader.readAsDataURL(arquivo);
  };

  const handleInserir = () => {
    const paginaSegura = Math.max(1, Math.min(totalPaginas || 1, paginaDestino));

    if (aba === 'assinar') {
      const canvas = canvasRef.current;
      if (!canvas || !temTraco) return;
      // Exporta PNG com canal alfa transparente (RN-06.4)
      const dataUrl = canvas.toDataURL('image/png');
      const base64 = dataUrl.split(',')[1];
      onAdicionarOverlay({
        id: `sig-${crypto.randomUUID().slice(0, 8)}`,
        page: paginaSegura,
        type: 'signature',
        x_pct: 12,
        y_pct: 74,
        width_pct: 32,
        height_pct: 10,
        data_base64: base64,
        mime_type: 'image/png',
      });
      onFechar();
      return;
    }

    if (previewUpload) {
      onAdicionarOverlay({
        id: `img-${crypto.randomUUID().slice(0, 8)}`,
        page: paginaSegura,
        type: 'image',
        x_pct: 15,
        y_pct: 12,
        width_pct: 28,
        height_pct: 14,
        data_base64: previewUpload.dataBase64,
        mime_type: previewUpload.mimeType,
      });
      onFechar();
    }
  };

  return (
    <div className="signature-pad" role="dialog" aria-modal="true" aria-label="Inserir assinatura ou imagem">
      <div className="signature-pad__caixa">
        <header className="signature-pad__cabecalho">
          <h2 className="signature-pad__titulo">Assinatura e Imagens (Overlay)</h2>
          <button
            type="button"
            className="signature-pad__fechar"
            onClick={onFechar}
            aria-label="Fechar"
          >
            <X size={18} />
          </button>
        </header>

        <div className="signature-pad__abas">
          <button
            type="button"
            className={`signature-pad__aba ${
              aba === 'assinar' ? 'signature-pad__aba--ativa' : ''
            }`}
            onClick={() => setAba('assinar')}
          >
            <PenTool size={14} />
            <span>Desenhar Assinatura</span>
          </button>
          <button
            type="button"
            className={`signature-pad__aba ${
              aba === 'imagem' ? 'signature-pad__aba--ativa' : ''
            }`}
            onClick={() => setAba('imagem')}
          >
            <ImagePlus size={14} />
            <span>Enviar Imagem (PNG/JPG)</span>
          </button>
        </div>

        <div className="signature-pad__corpo">
          <div className="signature-pad__linha-opcoes">
            <label className="signature-pad__campo">
              <span>Página destino:</span>
              <input
                type="number"
                min={1}
                max={Math.max(1, totalPaginas)}
                value={paginaDestino}
                onChange={(e) => setPaginaDestino(Number(e.target.value) || 1)}
                className="signature-pad__numero"
              />
            </label>

            {aba === 'assinar' && (
              <div className="signature-pad__cores">
                <span>Cor:</span>
                <button
                  type="button"
                  className={`signature-pad__cor ${
                    corCaneta === '#0f172a' ? 'signature-pad__cor--ativa' : ''
                  }`}
                  style={{ backgroundColor: '#0f172a' }}
                  onClick={() => setCorCaneta('#0f172a')}
                  aria-label="Caneta preta"
                />
                <button
                  type="button"
                  className={`signature-pad__cor ${
                    corCaneta === '#1d4ed8' ? 'signature-pad__cor--ativa' : ''
                  }`}
                  style={{ backgroundColor: '#1d4ed8' }}
                  onClick={() => setCorCaneta('#1d4ed8')}
                  aria-label="Caneta azul"
                />
                <button
                  type="button"
                  className="signature-pad__limpar"
                  onClick={limparCanvas}
                >
                  <Eraser size={13} />
                  <span>Limpar</span>
                </button>
              </div>
            )}
          </div>

          {aba === 'assinar' ? (
            <div className="signature-pad__canvas-wrap">
              <canvas
                ref={canvasRef}
                width={540}
                height={180}
                className="signature-pad__canvas"
                onPointerDown={iniciarTraco}
                onPointerMove={moverTraco}
                onPointerUp={finalizarTraco}
                onPointerCancel={finalizarTraco}
              />
              <span className="signature-pad__dica">
                Desenhe com o mouse ou dedo. Exportado em PNG transparente.
              </span>
            </div>
          ) : (
            <div className="signature-pad__upload">
              <input
                type="file"
                accept="image/png,image/jpeg"
                onChange={(e) => handleSelecionarImagem(e.target.files?.[0])}
              />
              {erroUpload && <p className="signature-pad__erro">{erroUpload}</p>}
              {previewUpload && (
                <img
                  src={`data:${previewUpload.mimeType};base64,${previewUpload.dataBase64}`}
                  alt="Prévia da imagem"
                  className="signature-pad__preview-img"
                />
              )}
            </div>
          )}
        </div>

        <footer className="signature-pad__rodape">
          <button
            type="button"
            className="signature-pad__botao signature-pad__botao--secundario"
            onClick={onFechar}
          >
            Cancelar
          </button>
          <button
            type="button"
            className="signature-pad__botao signature-pad__botao--primario"
            onClick={handleInserir}
            disabled={aba === 'assinar' ? !temTraco : !previewUpload}
          >
            Inserir sobre o PDF
          </button>
        </footer>
      </div>
    </div>
  );
}
