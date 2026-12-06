from fastapi import APIRouter, HTTPException
from app.schemas.pdf_schemas import OutlineRequest, SecaoDocumento, SectionPatchRequest
from app.services.pdf_parser import extrair_secoes_markdown

router = APIRouter(prefix="/api/sections", tags=["Skill IA (Seções)"])


@router.post("/outline", response_model=list[SecaoDocumento])
async def obter_indice_secoes(payload: OutlineRequest) -> list[SecaoDocumento]:
    """
    Retorna apenas a árvore de seções (ID, título e intervalo de linhas).
    Permite que um agente de IA entenda o documento gastando o mínimo de tokens.
    """
    return extrair_secoes_markdown(payload.markdown)


@router.post("/patch")
async def aplicar_patch_secao(payload: SectionPatchRequest) -> dict[str, str]:
    """
    Substitui deterministicamente apenas as linhas da seção informada,
    preservando intacto o restante do documento e as imagens asset://img-N.
    """
    secoes = extrair_secoes_markdown(payload.markdown)
    alvo = next((s for s in secoes if s.id == payload.section_id), None)

    if not alvo:
        raise HTTPException(status_code=404, detail=f"Seção '{payload.section_id}' não encontrada.")

    linhas = payload.markdown.splitlines()
    novas_linhas = (
        linhas[: alvo.startLine - 1]
        + payload.new_content.splitlines()
        + linhas[alvo.endLine :]
    )
    return {"markdown": "\n".join(novas_linhas) + "\n"}
