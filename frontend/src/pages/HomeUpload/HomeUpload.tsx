import { useEffect, useRef, useState } from 'react';
import { FileCode2, FilePlus2, FileUp } from 'lucide-react';
import { Header } from '../../components/Header/Header';
import { UploadZone } from '../../components/UploadZone/UploadZone';
import { RecentList } from '../../components/RecentList/RecentList';
import { MdExportModal } from '../../components/MdExportModal/MdExportModal';
import type { DocumentoLocal } from '../../db/database';
import {
  baixarBlobComoArquivo,
  criarDocumentoMarkdownNativo,
  excluirDocumento,
  listarDocumentosRecentes,
  salvarDocumentoConvertido,
} from '../../db/documentRepository';
import {
  baixarZipMarkdownComImagens,
  converterPdfParaMarkdown,
  converterPdfParaMarkdownAvancado,
  verificarSaudeApi,
  type PdfToMarkdownResponse,
} from '../../services/api';
import './HomeUpload.css';

interface HomeUploadProps {
  /** Acionado quando o usuário abre um PDF recém-convertido ou um item do histórico */
  onAbrirDocumento: (docId: string) => void;
}

const TEMPLATE_MARKDOWN_INICIAL = `# Título do Documento

## 1. Introdução

Escreva ou cole seu conteúdo em **Markdown** aqui. Escolha um dos **5 temas visuais** na barra superior (Corporativo, Acadêmico, Currículo, Técnico ou Minimalista) e acompanhe o PDF atualizado em tempo real.

## 2. Checklist de Exemplo

- [x] Estrutura em Markdown GFM
- [ ] Revisar seções e tabelas
- [ ] Baixar PDF final

| Item | Descrição | Status |
| --- | --- | --- |
| Tema visual | Personalizável na barra superior | Ativo |
| Paginação | Numeração automática no rodapé | Ativo |
`;

/**
 * Tela 1 do MarkPDF: concentra o upload de PDFs, atalhos bidirecionais
 * PDF → .MD (RF-01) e .MD → PDF (RF-02), e o histórico local (IndexedDB).
 */
export function HomeUpload({ onAbrirDocumento }: HomeUploadProps) {
  const [apiPronta, setApiPronta] = useState(false);
  const [carregandoUpload, setCarregandoUpload] = useState(false);
  const [convertendoMd, setConvertendoMd] = useState(false);
  const [gerandoZip, setGerandoZip] = useState(false);
  const [erroAcao, setErroAcao] = useState<string | null>(null);
  const [documentos, setDocumentos] = useState<DocumentoLocal[]>([]);

  // Estado do modal PDF → .MD direto da Tela 1 (RF-01)
  const [arquivoParaMd, setArquivoParaMd] = useState<File | null>(null);
  const [resultadoMdModal, setResultadoMdModal] = useState<PdfToMarkdownResponse | null>(null);

  const inputPdfParaMdRef = useRef<HTMLInputElement | null>(null);
  const inputImportarMdRef = useRef<HTMLInputElement | null>(null);

  /** Carrega a lista de arquivos recentes salvos no IndexedDB */
  const recarregarHistorico = async () => {
    const lista = await listarDocumentosRecentes();
    setDocumentos(lista);
  };

  useEffect(() => {
    verificarSaudeApi().then(setApiPronta);
    recarregarHistorico();
  }, []);

  /** Converte o PDF enviado, salva no IndexedDB e abre na Tela 2 */
  const handleUpload = async (arquivo: File) => {
    setErroAcao(null);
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

  /** Atalho direto RF-01: converte PDF em Markdown limpo e abre o modal .md-export-modal */
  const handleConverterPdfParaMd = async (arquivo: File | undefined) => {
    if (!arquivo) return;
    setErroAcao(null);
    setConvertendoMd(true);
    try {
      const res = await converterPdfParaMarkdownAvancado(arquivo, arquivo.name, {
        includeImages: true,
        ocrFallback: true,
      });
      setArquivoParaMd(arquivo);
      setResultadoMdModal(res);
    } catch (erro) {
      setErroAcao(erro instanceof Error ? erro.message : 'Erro ao converter PDF para Markdown.');
    } finally {
      setConvertendoMd(false);
    }
  };

  /** Atalho RF-02: importa arquivo .md existente e abre no editor com temas CSS */
  const handleImportarMarkdown = async (arquivo: File | undefined) => {
    if (!arquivo) return;
    setErroAcao(null);
    const texto = await arquivo.text();
    const salvo = await criarDocumentoMarkdownNativo(arquivo.name, texto, 'corporativo', 'A4');
    await recarregarHistorico();
    onAbrirDocumento(salvo.id);
  };

  /** Atalho RF-02: cria documento Markdown em branco pronto para estilizar e exportar */
  const handleNovoMarkdownEmBranco = async () => {
    const salvo = await criarDocumentoMarkdownNativo(
      'novo-documento.md',
      TEMPLATE_MARKDOWN_INICIAL,
      'corporativo',
      'A4'
    );
    await recarregarHistorico();
    onAbrirDocumento(salvo.id);
  };

  const handleBaixarMdModal = () => {
    if (!resultadoMdModal) return;
    const blob = new Blob([resultadoMdModal.markdown], { type: 'text/markdown;charset=utf-8' });
    baixarBlobComoArquivo(blob, resultadoMdModal.filename);
  };

  const handleBaixarZipModal = async () => {
    if (!arquivoParaMd) return;
    setGerandoZip(true);
    try {
      const { blob, downloadName } = await baixarZipMarkdownComImagens(
        arquivoParaMd,
        arquivoParaMd.name
      );
      baixarBlobComoArquivo(blob, downloadName);
    } finally {
      setGerandoZip(false);
    }
  };

  const handleExcluir = async (docId: string) => {
    await excluirDocumento(docId);
    await recarregarHistorico();
  };

  const handleBaixar = (documento: DocumentoLocal) => {
    if (documento.originMode === 'markdown_native' && documento.originalPdfBlob.size === 0) {
      const blobMd = new Blob([documento.markdown], { type: 'text/markdown;charset=utf-8' });
      baixarBlobComoArquivo(blobMd, documento.filename.replace(/\.pdf$/i, '.md'));
      return;
    }
    baixarBlobComoArquivo(documento.originalPdfBlob, documento.filename);
  };

  return (
    <div className="home-upload">
      <Header apiPronta={apiPronta} />

      <main className="home-upload__conteudo">
        <UploadZone onArquivoSelecionado={handleUpload} carregando={carregandoUpload} />

        {/* Atalhos bidirecionais RF-01 (PDF → .MD) e RF-02 (.MD → PDF com temas) */}
        <section className="home-upload__atalhos" aria-label="Fluxos rápidos PDF e Markdown">
          <input
            ref={inputPdfParaMdRef}
            type="file"
            accept="application/pdf,.pdf"
            hidden
            onChange={(e) => {
              handleConverterPdfParaMd(e.target.files?.[0]);
              e.target.value = '';
            }}
          />
          <input
            ref={inputImportarMdRef}
            type="file"
            accept=".md,.markdown,text/markdown,text/plain"
            hidden
            onChange={(e) => {
              handleImportarMarkdown(e.target.files?.[0]);
              e.target.value = '';
            }}
          />

          <button
            type="button"
            className="home-upload__atalho"
            onClick={() => inputPdfParaMdRef.current?.click()}
            disabled={convertendoMd}
          >
            <FileCode2 size={18} className="home-upload__atalho-icone" />
            <span className="home-upload__atalho-texto">
              <strong>{convertendoMd ? 'Convertendo PDF...' : 'Converter PDF → .MD'}</strong>
              <small>Extrai Markdown limpo, tokens e .ZIP com imagens</small>
            </span>
          </button>

          <button
            type="button"
            className="home-upload__atalho"
            onClick={() => inputImportarMdRef.current?.click()}
          >
            <FileUp size={18} className="home-upload__atalho-icone" />
            <span className="home-upload__atalho-texto">
              <strong>Criar a partir de Markdown (.md)</strong>
              <small>Importe um .md e gere PDF com temas visuais</small>
            </span>
          </button>

          <button
            type="button"
            className="home-upload__atalho"
            onClick={handleNovoMarkdownEmBranco}
          >
            <FilePlus2 size={18} className="home-upload__atalho-icone" />
            <span className="home-upload__atalho-texto">
              <strong>Novo documento em branco</strong>
              <small>Escreva em Markdown com 5 temas prontos</small>
            </span>
          </button>
        </section>

        {erroAcao && (
          <p className="home-upload__erro" role="alert">
            {erroAcao}
          </p>
        )}

        <RecentList
          documentos={documentos}
          onEditar={onAbrirDocumento}
          onBaixar={handleBaixar}
          onExcluir={handleExcluir}
        />
      </main>

      {resultadoMdModal && (
        <MdExportModal
          resultado={resultadoMdModal}
          gerandoZip={gerandoZip}
          onFechar={() => {
            setResultadoMdModal(null);
            setArquivoParaMd(null);
          }}
          onBaixarMd={handleBaixarMdModal}
          onBaixarZip={arquivoParaMd ? handleBaixarZipModal : undefined}
        />
      )}
    </div>
  );
}
