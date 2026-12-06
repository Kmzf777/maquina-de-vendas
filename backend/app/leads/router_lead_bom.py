"""Rotas da S5 (05/12/2026): marcação de "lead bom" e troca manual do segmento.

Quem chama é o proxy do Next (`frontend/src/app/api/leads/[id]/lead-bom|segmento|classificacao`),
que confere o login e manda em `by` o e-mail de quem clicou. `async def` de propósito, como as
demais rotas de `leads/router.py`: as chamadas ao banco são curtas."""
from __future__ import annotations

from fastapi import APIRouter, HTTPException
from pydantic import BaseModel

from app.leads import lead_bom, segmento_manual

router = APIRouter(prefix="/api/leads", tags=["leads"])


class LeadBomPayload(BaseModel):
    marcado: bool
    by: str | None = None


class SegmentoPayload(BaseModel):
    segmento: str
    by: str | None = None


def _executar(fn, *args):
    try:
        return fn(*args)
    except segmento_manual.SegmentoInvalido as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc
    except lead_bom.LeadNaoEncontrado as exc:
        raise HTTPException(status_code=404, detail="Lead não encontrado") from exc
    except lead_bom.Indisponivel as exc:
        raise HTTPException(status_code=503, detail="Marcação indisponível (banco sem a migração da S5)") from exc


@router.get("/{lead_id}/classificacao")
async def classificacao(lead_id: str):
    return _executar(lead_bom.estado, lead_id)


@router.post("/{lead_id}/lead-bom")
async def marcar_lead_bom(lead_id: str, payload: LeadBomPayload):
    return _executar(lead_bom.definir, lead_id, payload.marcado, payload.by)


@router.post("/{lead_id}/segmento")
async def trocar_segmento(lead_id: str, payload: SegmentoPayload):
    return _executar(segmento_manual.trocar, lead_id, payload.segmento, payload.by)
