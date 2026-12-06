import { useRef, useState, type ChangeEvent, type DragEvent } from 'react';
import { Loader2, Upload } from 'lucide-react';
import './UploadZone.css';

/** Limite máximo de tamanho de arquivo alinhado ao contrato da API FastAPI */
const TAMANHO_MAXIMO_MB = 15;
const TAMANHO_MAXIMO_BYTES = TAMANHO_MAXIMO_MB * 1024 * 1024;

interface UploadZoneProps {
  /** Callback acionado quando um PDF válido é selecionado pelo usuário */
  onArquivoSelecionado: (arquivo: File) => Promise<void>;
  /** Controla o estado visual de processamento durante o parse/OCR */
  carregando: boolean;
}

/**
 * Área de envio de PDF com suporte a drag-and-drop (desktop) e seletor nativo (mobile).
 */
export function UploadZone({ onArquivoSelecionado, carregando }: UploadZoneProps) {
  const inputRef = useRef<HTMLInputElement>(null);
  const [arrastando, setArrastando] = useState(false);
  const [mensagemErro, setMensagemErro] = useState<string | null>(null);

  /** Valida extensão/MIME e tamanho antes de disparar o envio para a API */
  const validarEProcessar = async (arquivo?: File) => {
    if (!arquivo) return;
    setMensagemErro(null);

    const ehPdf = arquivo.type === 'application/pdf' || arquivo.name.toLowerCase().endsWith('.pdf');
    if (!ehPdf) {
      setMensagemErro('Selecione apenas arquivos no formato .pdf.');
      return;
    }

    if (arquivo.size > TAMANHO_MAXIMO_BYTES) {
      setMensagemErro(`O arquivo ultrapassa o limite de ${TAMANHO_MAXIMO_MB} MB.`);
      return;
    }

    try {
      await onArquivoSelecionado(arquivo);
    } catch (erro) {
      const mensagem = erro instanceof Error ? erro.message : 'Não foi possível processar o PDF.';
      setMensagemErro(mensagem);
    } finally {
      // Limpa o input para permitir selecionar o mesmo arquivo novamente se necessário
      if (inputRef.current) inputRef.current.value = '';
    }
  };

  const handleInputChange = (evento: ChangeEvent<HTMLInputElement>) => {
    validarEProcessar(evento.target.files?.[0]);
  };

  const handleDragOver = (evento: DragEvent<HTMLDivElement>) => {
    evento.preventDefault();
    if (!arrastando) setArrastando(true);
  };

  const handleDragLeave = () => setArrastando(false);

  const handleDrop = (evento: DragEvent<HTMLDivElement>) => {
    evento.preventDefault();
    setArrastando(false);
    validarEProcessar(evento.dataTransfer.files?.[0]);
  };

  const classesBloco = [
    'upload-zone',
    arrastando ? 'upload-zone--arrastando' : '',
    carregando ? 'upload-zone--carregando' : '',
  ]
    .filter(Boolean)
    .join(' ');

  return (
    <section
      className={classesBloco}
      onDragOver={handleDragOver}
      onDragLeave={handleDragLeave}
      onDrop={handleDrop}
      aria-label="Área de upload de arquivo PDF"
    >
      <input
        ref={inputRef}
        type="file"
        accept="application/pdf,.pdf"
        className="upload-zone__input"
        onChange={handleInputChange}
        disabled={carregando}
      />

      <button
        type="button"
        className="upload-zone__botao"
        onClick={() => inputRef.current?.click()}
        disabled={carregando}
      >
        {carregando ? <Loader2 size={18} className="spin" /> : <Upload size={18} />}
        <span>{carregando ? 'CONVERTENDO PDF...' : 'UPLOAD PDF'}</span>
      </button>

      <p className="upload-zone__dica">
        Arraste um PDF ou clique para selecionar (máx. {TAMANHO_MAXIMO_MB} MB)
      </p>

      {mensagemErro && (
        <p className="upload-zone__erro" role="alert">
          {mensagemErro}
        </p>
      )}
    </section>
  );
}
