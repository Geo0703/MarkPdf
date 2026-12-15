import base64
import hashlib
import fitz  # PyMuPDF
from app.schemas.pdf_schemas import BlocoLayout, PageTransformResponse
from app.services.pdf_builder import _extrair_blocos_editados
from app.services.pdf_cache import cache_pdf_sessao
from app.services.pdf_parser import extrair_secoes_markdown, processar_pdf

LIMITE_MESCLAGEM_BYTES = 15 * 1024 * 1024  # 15 MB (RN-05.3)
ROTACOES_VALIDAS = {0, 90, 180, 270}


def transformar_paginas_pdf(
    pdf_base_bytes: bytes,
    filename: str,
    order: list[int] | None = None,
    rotations: dict[int, int] | None = None,
    merge_pdfs: list[bytes] | None = None,
    merge_after_page: int | None = None,
    blocos_atuais: list[BlocoLayout] | None = None,
    markdown_atual: str | None = None,
) -> PageTransformResponse:
    """
    Executa transformações estruturais de páginas sobre um PDF (RF-05):
    - Reordenação e exclusão via `order` (1-indexed), impedindo documento vazio (RN-05.1).
    - Rotação por página (`90`, `180`, `270`).
    - Mesclagem de PDFs extras respeitando o limite global de 15 MB (RN-05.3).
    - Remapeamento de `blocks` e preservação das edições feitas nas páginas mantidas (RN-05.2).
    """
    lista_merge = merge_pdfs or []
    total_bytes = len(pdf_base_bytes) + sum(len(item) for item in lista_merge)
    if total_bytes > LIMITE_MESCLAGEM_BYTES:
        raise ValueError("MERGE_SIZE_LIMIT_EXCEEDED")

    doc_origem = fitz.open(stream=pdf_base_bytes, filetype="pdf")
    if doc_origem.is_encrypted:
        doc_origem.close()
        raise ValueError("ENCRYPTED_PDF")

    total_origem = len(doc_origem)
    ordem_final = list(range(1, total_origem + 1)) if order is None else list(order)

    if len(ordem_final) < 1:
        doc_origem.close()
        raise ValueError("EMPTY_DOCUMENT_NOT_ALLOWED")

    for num_pag in ordem_final:
        if num_pag < 1 or num_pag > total_origem:
            doc_origem.close()
            raise ValueError(f"Página inválida na ordem solicitada: {num_pag}.")

    # Aplica reordenação/exclusão mantendo uma nova cópia limpa
    indices_zero = [p - 1 for p in ordem_final]
    doc_origem.select(indices_zero)

    # Aplica rotações solicitadas (chave 1-indexed referenciando a página original ou nova posição)
    mapa_rotacoes = rotations or {}
    for nova_pos_idx, pag_original in enumerate(ordem_final):
        angulo = mapa_rotacoes.get(pag_original, mapa_rotacoes.get(nova_pos_idx + 1, 0))
        if angulo:
            if angulo not in ROTACOES_VALIDAS:
                doc_origem.close()
                raise ValueError(f"Ângulo de rotação inválido: {angulo}. Use 90, 180 ou 270.")
            pag = doc_origem[nova_pos_idx]
            pag.set_rotation((pag.rotation + angulo) % 360)

    # Acompanha de qual página original cada nova página veio (None = página mesclada)
    origem_por_nova_pagina: list[int | None] = list(ordem_final)

    # Insere PDFs mesclados na posição desejada (início, fim ou após página N)
    for bytes_extra in lista_merge:
        doc_extra = fitz.open(stream=bytes_extra, filetype="pdf")
        if doc_extra.is_encrypted:
            doc_extra.close()
            doc_origem.close()
            raise ValueError("ENCRYPTED_PDF")
        qtd_extra = len(doc_extra)
        if merge_after_page is not None:
            pos_insercao = max(0, min(len(doc_origem), merge_after_page))
        else:
            pos_insercao = len(doc_origem)
        doc_origem.insert_pdf(doc_extra, start_at=pos_insercao)
        doc_extra.close()
        origem_por_nova_pagina[pos_insercao:pos_insercao] = [None] * qtd_extra

    novo_pdf_bytes = doc_origem.tobytes(garbage=3, deflate=True)
    total_novo = len(doc_origem)
    doc_origem.close()

    # Salva o PDF transformado no cache de sessão com seu novo SHA-256
    nova_chave_cache = hashlib.sha256(novo_pdf_bytes).hexdigest()
    cache_pdf_sessao.salvar(nova_chave_cache, novo_pdf_bytes)

    # Remapeamento inteligente preservando edições das páginas mantidas (RN-05.2)
    edicoes_atuais = _extrair_blocos_editados(markdown_atual or "") if markdown_atual else {}
    blocos_por_pag_orig: dict[int, list[BlocoLayout]] = {}
    for bloco in blocos_atuais or []:
        blocos_por_pag_orig.setdefault(bloco.page, []).append(bloco)

    precisa_reparse_mescladas = any(orig is None for orig in origem_por_nova_pagina) or not blocos_atuais
    parsed_novo = (
        processar_pdf(novo_pdf_bytes, filename=filename, ocr_mode="auto")
        if precisa_reparse_mescladas
        else None
    )
    blocos_parsed_por_pag: dict[int, list[BlocoLayout]] = {}
    if parsed_novo:
        for b in parsed_novo.blocks:
            blocos_parsed_por_pag.setdefault(b.page, []).append(b)

    novos_blocos: list[BlocoLayout] = []
    partes_md: list[str] = []

    for nova_pagina, pag_orig in enumerate(origem_por_nova_pagina, start=1):
        rotacionada = bool(pag_orig and mapa_rotacoes.get(pag_orig, 0))
        if pag_orig is not None and not rotacionada and pag_orig in blocos_por_pag_orig:
            for idx_b, bloco_ant in enumerate(blocos_por_pag_orig[pag_orig], start=1):
                novo_id = f"p{nova_pagina}-b{idx_b}"
                texto_editado = edicoes_atuais.get(bloco_ant.id, bloco_ant.original_markdown)
                novos_blocos.append(
                    bloco_ant.model_copy(update={"id": novo_id, "page": nova_pagina})
                )
                partes_md.append(f"<!-- block:{novo_id} -->\n{texto_editado}")
        else:
            for idx_b, bloco_p in enumerate(blocos_parsed_por_pag.get(nova_pagina, []), start=1):
                novo_id = f"p{nova_pagina}-b{idx_b}"
                novos_blocos.append(
                    bloco_p.model_copy(update={"id": novo_id, "page": nova_pagina})
                )
                partes_md.append(f"<!-- block:{novo_id} -->\n{bloco_p.original_markdown}")

    markdown_final = "\n\n".join(partes_md).strip()
    if markdown_final:
        markdown_final += "\n"

    return PageTransformResponse(
        filename=filename,
        page_count=total_novo,
        pdf_base64=base64.b64encode(novo_pdf_bytes).decode("ascii"),
        pdf_cache_key=nova_chave_cache,
        markdown=markdown_final,
        sections=extrair_secoes_markdown(markdown_final),
        blocks=novos_blocos,
    )
