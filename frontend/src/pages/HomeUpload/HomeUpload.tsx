import { useEffect, useState } from 'react';
import { Header } from '../../components/Header/Header';
import { UploadZone } from '../../components/UploadZone/UploadZone';
import { RecentList } from '../../components/RecentList/RecentList';
import type { DocumentoLocal } from '../../db/database';
import {
  baixarBlobComoArquivo,
  excluirDocumento,
  listarDocumentosRecentes,
  salvarDocumentoConvertido,
} from '../../db/documentRepository';
import { converterPdfParaMarkdown, verificarSaudeApi } from '../../services/api';
import './HomeUpload.css';

interface HomeUploadProps {
  /** Acionado quando o usuário abre um PDF recém-convertido ou um item do histórico */
  onAbrirDocumento: (docId: string) => void;
}

/**
 * Tela 1 do MarkPDF: concentra o upload de PDFs e o histórico local (IndexedDB).
 */
export function HomeUpload({ onAbrirDocumento }: HomeUploadProps) {
  const [apiPronta, setApiPronta] = useState(false);
  const [carregandoUpload, setCarregandoUpload] = useState(false);
  const [documentos, setDocumentos] = useState<DocumentoLocal[]>([]);

  /** Carrega a lista de arquivos recentes salvos no IndexedDB */
  const recarregarHistorico = async () => {
    const lista = await listarDocumentosRecentes();
    setDocumentos(lista);
  };

  useEffect(() => {
    // Dispara warm-up da API e carrega histórico local em paralelo
    verificarSaudeApi().then(setApiPronta);
    recarregarHistorico();
  }, []);

  /** Converte o PDF enviado, salva no IndexedDB e abre na Tela 2 */
  const handleUpload = async (arquivo: File) => {
    setCarregandoUpload(true);
    try {
      const resultado = await converterPdfParaMarkdown(arquivo);
      const salvo = await salvarDocumentoConvertido(arquivo, resultado);
      await recarregarHistorico();
      onAbrirDocumento(salvo.id);
    } finally {
      setCarregandoUpload(false);
    }
  };

  /** Remove o documento selecionado após confirmação do usuário */
  const handleExcluir = async (docId: string) => {
    await excluirDocumento(docId);
    await recarregarHistorico();
  };

  /** Faz download imediato do PDF armazenado localmente */
  const handleBaixar = (documento: DocumentoLocal) => {
    baixarBlobComoArquivo(documento.originalPdfBlob, documento.filename);
  };

  return (
    <div className="home-upload">
      <Header apiPronta={apiPronta} />

      <main className="home-upload__conteudo">
        <UploadZone onArquivoSelecionado={handleUpload} carregando={carregandoUpload} />

        <RecentList
          documentos={documentos}
          onEditar={onAbrirDocumento}
          onBaixar={handleBaixar}
          onExcluir={handleExcluir}
        />
      </main>
    </div>
  );
}
