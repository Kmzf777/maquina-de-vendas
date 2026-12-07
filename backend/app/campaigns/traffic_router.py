"""Endpoints do Relatório Campanhas (/trafego): agregação por canal+campanha e drill-down.

Todas as rotas exigem o JWT de admin (`exigir_admin`), que a proxy do Next repassa
(frontend/api/traffic/*, via `adminProxy`). O backend é público em api.canastrainteligencia.com:
antes de 06/11/2026 o /leads devolvia nome e telefone de lead para qualquer um, e o /sync-ads
disparava chamadas às APIs de anúncio sem login (frente F1).

O modo padrão é "periodo" (12/11/2026): cada coluna conta pela própria data — leads, conversas e
closer de quem entrou no período; clientes, pedidos e receita de toda venda do período. "lead"
(por turma) mostra só os leads que entraram e as vendas deles até 30/90 dias; "sale" (só quem
comprou) segue aceito para links antigos.
"""
import uuid

from fastapi import APIRouter, Depends, HTTPException
from fastapi.security import HTTPAuthorizationCredentials, HTTPBearer
from pydantic import BaseModel

from app.auth.jwt import validate_token
from app.campaigns.traffic_attribution import (
    AtribuicaoInvalida, LeadNaoEncontrado, atribuir_campanha, campanhas_com_gasto,
)
from app.campaigns.traffic_report import traffic_report, campaign_leads, campaign_detail
from app.campaigns.traffic_coorte import traffic_cohort
from app.campaigns.ad_spend_sync import sync_all_ad_spend, ultimas_rodadas

router = APIRouter(prefix="/api/traffic", tags=["traffic"])

MODO_PADRAO = "periodo"


def _modo(mode: str | None) -> str:
    return mode if mode in ("periodo", "lead", "sale") else MODO_PADRAO


_bearer = HTTPBearer(auto_error=False)


def exigir_admin(credentials: HTTPAuthorizationCredentials | None = Depends(_bearer)) -> str:
    """E-mail do admin logado, do JWT do Supabase que a proxy do Next repassa.

    Vale para todas as rotas deste router: o backend é alcançável em api.canastrainteligencia.com
    e sem esta guarda qualquer requisição externa leria nome e telefone de lead (/leads) ou
    reescreveria a origem de um lead (atribuição). Função de módulo (não `require_role(...)`
    inline) para o teste poder sobrepor a dependência."""
    if credentials is None:
        raise HTTPException(status_code=401, detail="Não autenticado")
    payload = validate_token(f"Bearer {credentials.credentials}")
    if (payload.get("app_metadata") or {}).get("role") != "admin":
        raise HTTPException(status_code=403, detail="Permissão insuficiente")
    return str(payload.get("email") or payload.get("sub") or "admin")


@router.get("/report")
def traffic_report_endpoint(period: str = "30d", mode: str = MODO_PADRAO,
                                  date_from: str | None = None, date_to: str | None = None,
                                  _admin: str = Depends(exigir_admin)):
    """Relatório agregado por canal+campanha."""
    return traffic_report(period=period, mode=_modo(mode), date_from=date_from, date_to=date_to)


@router.get("/coorte")
def traffic_coorte_endpoint(period: str = "30d", date_from: str | None = None,
                            date_to: str | None = None, _admin: str = Depends(exigir_admin)):
    """Visão por coorte (S15, A5/H43): leads que entraram no período e as vendas deles até 90
    dias, com kit separado de pedido e segmento dentro da campanha. A tabela de /report não muda."""
    return traffic_cohort(period=period, date_from=date_from, date_to=date_to)


@router.get("/leads")
def traffic_leads_endpoint(channel: str, campaign: str, period: str = "30d",
                                 mode: str = MODO_PADRAO, date_from: str | None = None,
                                 date_to: str | None = None, _admin: str = Depends(exigir_admin)):
    """Leads de uma campanha específica (drill-down). Devolve nome e telefone: só admin."""
    return {"leads": campaign_leads(channel=channel, campaign=campaign, period=period,
                                    mode=_modo(mode), date_from=date_from, date_to=date_to)}


@router.get("/campaign")
def traffic_campaign_endpoint(channel: str, campaign: str, period: str = "30d",
                                    mode: str = MODO_PADRAO, date_from: str | None = None,
                                    date_to: str | None = None, _admin: str = Depends(exigir_admin)):
    """Detalhe completo de uma campanha (KPIs + leads + série)."""
    return campaign_detail(channel=channel, campaign=campaign, period=period, mode=_modo(mode),
                           date_from=date_from, date_to=date_to)


@router.post("/sync-ads")
async def sync_ads_endpoint(_admin: str = Depends(exigir_admin)):
    """Dispara o sync de investimento (Google + Meta) sob demanda (botão Atualizar).

    `errors` sobe junto: a UI precisa separar "dia sem gasto" de "API caiu" — foi essa
    confusão que deixou o Google Ads dez dias sem sincronizar sem ninguém perceber."""
    res = await sync_all_ad_spend(days=30, origem="manual")
    return {**res, "synced": int(res.get("google", 0) or 0) + int(res.get("meta", 0) or 0)}


@router.get("/sync-status")
def sync_status_endpoint(_admin: str = Depends(exigir_admin)):
    """Última rodada do sync por plataforma (ok/falha/aviso, quando e o motivo), para a linha
    embaixo do botão Atualizar."""
    return {"plataformas": ultimas_rodadas()}


class CampanhaManualBody(BaseModel):
    canal: str | None = None
    campanha_id: str | None = None
    campanha_nome: str | None = None
    remover: bool = False


@router.get("/campanhas")
def traffic_campanhas_endpoint(_admin: str = Depends(exigir_admin)):
    """Campanhas com gasto nos últimos 120 dias (select da atribuição manual)."""
    return {"campanhas": campanhas_com_gasto()}


@router.patch("/leads/{lead_id}/campanha")
def traffic_lead_campanha_endpoint(lead_id: str, body: CampanhaManualBody,
                                   por: str = Depends(exigir_admin)):
    """Atribui (ou remove, com `remover: true`) a campanha de origem de um lead."""
    try:
        uuid.UUID(lead_id)
    except ValueError:
        raise HTTPException(status_code=422, detail="lead_id inválido")
    try:
        return atribuir_campanha(lead_id, canal=body.canal, campanha_id=body.campanha_id,
                                 campanha_nome=body.campanha_nome, remover=body.remover, por=por)
    except AtribuicaoInvalida as exc:
        raise HTTPException(status_code=422, detail=str(exc))
    except LeadNaoEncontrado:
        raise HTTPException(status_code=404, detail="lead não encontrado")
