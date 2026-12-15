from fastapi import APIRouter, HTTPException
from app.schemas.pdf_schemas import (
    OutlineRequest,
    SecaoDocumento,
    SectionPatchRequest,
    SectionReadRequest,
    SectionReadResponse,
)
from app.services.pdf_parser import calcular_hash_secao, extrair_secoes_markdown

router = APIRouter(prefix="/api/sections", tags=["Skill IA / MCP (Seções)"])


def _detalhe_secao_nao_encontrada(section_id: str, secoes: list[SecaoDocumento]) -> dict:
    """
    Monta resposta HTTP 404 semântica e autocorrigível contendo os `section_id` válidos
    do documento para que agentes de IA corrijam chamadas sem reiniciar o fluxo (RN-03.3).
    """
    ids_validos = [s.id for s in secoes]
    return {
        "message": f"Seção '{section_id}' não encontrada.",
        "available_section_ids": ids_validos,
        "sections_hint": [{"id": s.id, "title": s.title} for s in secoes[:12]],
    }


@router.post("/outline", response_model=list[SecaoDocumento])
async def obter_indice_secoes(payload: OutlineRequest) -> list[SecaoDocumento]:
    """
    Retorna apenas a árvore de seções (ID, título, nível, linhas, prévia <= 120 chars e hash).
    Permite que agentes de IA e servidores MCP economizem >= 70% de tokens (RN-03.1).
    """
    return extrair_secoes_markdown(payload.markdown)


@router.post("/read", response_model=SectionReadResponse)
async def ler_secao_isolada(payload: SectionReadRequest) -> SectionReadResponse:
    """
    Retorna exclusivamente o Markdown da seção solicitada + seu `content_hash` (RF-03).
    """
    secoes = extrair_secoes_markdown(payload.markdown)
    alvo = next((s for s in secoes if s.id == payload.section_id), None)

    if not alvo:
        raise HTTPException(
            status_code=404,
            detail=_detalhe_secao_nao_encontrada(payload.section_id, secoes),
        )

    linhas = payload.markdown.splitlines()
    trecho = "\n".join(linhas[alvo.startLine - 1 : alvo.endLine])
    return SectionReadResponse(
        section_id=alvo.id,
        title=alvo.title,
        level=alvo.level,
        startLine=alvo.startLine,
        endLine=alvo.endLine,
        content_hash=alvo.content_hash or calcular_hash_secao(trecho),
        markdown=trecho,
    )


@router.post("/patch")
async def aplicar_patch_secao(payload: SectionPatchRequest) -> dict[str, str]:
    """
    Substitui deterministicamente apenas as linhas da seção informada, preservando o
    restante do documento e as imagens `asset://img-N`.
    Quando `expected_hash` é informado, valida controle de concorrência e retorna HTTP 409
    se a seção tiver sido modificada previamente (RN-03.2).
    """
    secoes = extrair_secoes_markdown(payload.markdown)
    alvo = next((s for s in secoes if s.id == payload.section_id), None)

    if not alvo:
        raise HTTPException(
            status_code=404,
            detail=_detalhe_secao_nao_encontrada(payload.section_id, secoes),
        )

    linhas = payload.markdown.splitlines()
    trecho_atual = "\n".join(linhas[alvo.startLine - 1 : alvo.endLine])
    hash_atual = alvo.content_hash or calcular_hash_secao(trecho_atual)

    if payload.expected_hash and payload.expected_hash != hash_atual:
        raise HTTPException(
            status_code=409,
            detail={
                "message": f"Conflito de versão na seção '{payload.section_id}'.",
                "expected_hash": payload.expected_hash,
                "current_hash": hash_atual,
            },
        )

    novas_linhas = (
        linhas[: alvo.startLine - 1]
        + payload.new_content.splitlines()
        + linhas[alvo.endLine :]
    )
    novo_hash = calcular_hash_secao(payload.new_content)
    return {
        "markdown": "\n".join(novas_linhas) + "\n",
        "section_id": payload.section_id,
        "new_hash": novo_hash,
    }
