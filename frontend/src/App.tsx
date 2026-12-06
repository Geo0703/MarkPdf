import { useState } from 'react';
import { HomeUpload } from './pages/HomeUpload/HomeUpload';
import { EditorWorkspace } from './pages/EditorWorkspace/EditorWorkspace';

/**
 * Componente raiz do MarkPDF.
 * Gerencia a navegação entre a Tela 1 (Upload/Histórico) e a Tela 2 (Editor/Preview).
 */
export function App() {
  const [documentoAtivoId, setDocumentoAtivoId] = useState<string | null>(null);

  if (documentoAtivoId) {
    return (
      <EditorWorkspace
        docId={documentoAtivoId}
        onVoltar={() => setDocumentoAtivoId(null)}
      />
    );
  }

  return <HomeUpload onAbrirDocumento={setDocumentoAtivoId} />;
}

export default App;
