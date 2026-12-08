# backend/scripts/s5_teste_lead_bom.py
"""S5, decisão H76 do Rafael (08/12/2026): teste do "lead bom" ANTES de ligar o envio.

- Meta: `QualifiedLead` no conjunto do WhatsApp 950217978158864 (T1), com `test_event_code`,
  para aparecer na aba "Eventos de teste" do Gerenciador de Eventos.
- Google: `Oportunidade_Criada`, ação 7832557577 (T2), com `validateOnly` (o Google só valida e
  não registra nada).

As chaves (`CONVERSIONS_LEAD_BOM_ENABLED`, nome do evento, ação do Google, modo de teste) valem SÓ
dentro deste processo: o `.env` do servidor não muda e a varredura continua desligada.

ATENÇÃO (documentação da Meta, "Using the API", conferida em 08/12/2026): evento enviado com
`test_event_code` NÃO é descartado; entra no conjunto de dados e conta para medição. Por isso:
1. o teste usa um lead que o João marcou de verdade (o evento é verdadeiro);
2. depois do envio à Meta aceito, `--gravar-fila` grava a linha em `ad_conversions` como
   `enviado`, com a mesma `dedupe_key` da varredura: quando o envio for ligado, ela não manda de
   novo (a Meta não deduplica eventos de mensagens).
A marcação precisa ter até 7 dias no momento do envio (limite do `event_time` da Meta).

Sem `--enviar` é só o PLANO (só leitura): mostra as linhas que sairiam, sem dado pessoal.

    docker exec -i <api> python - --lead <uuid> < backend/scripts/s5_teste_lead_bom.py
    docker exec -i <api> python - --lead <uuid> --codigo-teste TEST12345 --enviar --gravar-fila < …
"""
from __future__ import annotations

import argparse
import json
import os
import sys
from datetime import datetime, timezone
from typing import Any

EVENTO_META = "QualifiedLead"
ACAO_GOOGLE = "7832557577"
_COLUNAS = "id,stage,segmento,ja_era_cliente,metadata,created_at,ctwa_clid,gclid,gbraid,wbraid,lead_bom,lead_bom_em"


class TesteRecusado(Exception):
    pass


def ambiente(codigo_teste: str | None) -> dict[str, str]:
    codigo = (codigo_teste or "").strip()
    if not codigo:
        raise TesteRecusado("sem o código da aba 'Eventos de teste' o evento sairia como real comum")
    return {
        "CONVERSIONS_LEAD_BOM_ENABLED": "true",
        "CONVERSIONS_LEAD_BOM_META_EVENT": EVENTO_META,
        "CONVERSIONS_LEAD_BOM_WAIT_MINUTES": "0",
        "GOOGLE_ADS_CONVERSION_ACTION_LEAD_BOM": ACAO_GOOGLE,
        "CONVERSIONS_TEST_MODE": "true",
        "META_CAPI_TEST_EVENT_CODE": codigo,
    }


def linhas_do_teste(lead: dict[str, Any], entradas: list[dict[str, Any]], agora: datetime) -> list[dict[str, Any]]:
    """As linhas `lead_bom` que a varredura montaria agora (mesma função, `build_candidates`)."""
    from app.conversions.sweep import build_candidates

    rows = build_candidates(lead=lead, entradas=entradas, sales=[], opportunity_at=None, values={}, now=agora)
    return [r for r in rows if r["stage"] == "lead_bom"]


def _dt(v: Any) -> datetime:
    d = v if isinstance(v, datetime) else datetime.fromisoformat(str(v).replace("Z", "+00:00"))
    return d if d.tzinfo else d.replace(tzinfo=timezone.utc)


def resumo_da_linha(linha: dict[str, Any], contato: dict[str, Any], agora: datetime) -> dict[str, Any]:
    evento = EVENTO_META if linha["platform"] == "meta" else f"Oportunidade_Criada ({ACAO_GOOGLE})"
    return {
        "lead": str(linha["lead_id"])[:8],
        "plataforma": linha["platform"],
        "evento": evento,
        "tipo_do_clique": linha.get("click_id_type"),
        "clique_dias": round((agora - _dt(linha["click_at"])).total_seconds() / 86400, 1),
        "evento_horas": round((agora - _dt(linha["event_at"])).total_seconds() / 3600, 1),
        "tem_telefone": bool(contato.get("wa_id") or contato.get("phone")),
        "tem_email": bool(contato.get("email")),
    }


def linha_para_fila(linha: dict[str, Any], resposta: dict[str, Any] | None, agora: datetime) -> dict[str, Any]:
    """Linha da Meta aceita no teste, pronta para a fila como `enviado` (a varredura não reenvia)."""
    if linha.get("platform") != "meta":
        raise TesteRecusado("o Google só validou (validateOnly): a linha real sai quando ligar")
    return {**linha, "status": "enviado", "sent_at": agora.isoformat(), "attempts": 1,
            "next_attempt_at": agora.isoformat(), "last_error": None,
            "last_response": {"modo_teste": True, "test_event_code": True, "resposta": resposta}}


# ── Banco e envio ───────────────────────────────────────────────────────────
def _imprimir(obj: dict[str, Any]) -> None:
    sys.stdout.write(json.dumps(obj, ensure_ascii=False, default=str) + "\n")


def main() -> None:
    ap = argparse.ArgumentParser()
    ap.add_argument("--lead", required=True)
    ap.add_argument("--codigo-teste", default=os.getenv("META_CAPI_TEST_EVENT_CODE"))
    ap.add_argument("--enviar", action="store_true")
    ap.add_argument("--gravar-fila", action="store_true")
    ap.add_argument("--plataforma", choices=("meta", "google", "ambas"), default="ambas")
    args = ap.parse_args()

    # As chaves valem só aqui dentro; sem código de teste, o plano roda com um código fictício
    # (nada é enviado sem `--enviar`, e `--enviar` exige o código verdadeiro).
    if args.enviar and not (args.codigo_teste or "").strip():
        raise TesteRecusado("--enviar exige --codigo-teste (o código da aba 'Eventos de teste')")
    os.environ.update(ambiente(args.codigo_teste or "PLANO-SEM-ENVIO"))

    from app.conversions import google, meta
    from app.db.supabase import get_supabase

    sb = get_supabase()
    agora = datetime.now(timezone.utc)
    lead = (sb.table("leads").select(_COLUNAS).eq("id", args.lead).limit(1).execute().data or [None])[0]
    if not lead:
        raise TesteRecusado("lead não encontrado")
    contato = (sb.table("leads").select("id,email,phone,wa_id").eq("id", args.lead).limit(1).execute().data or [{}])[0]
    entradas = (sb.table("lead_events").select("id,lead_id,occurred_at,metadata")
                .eq("event_type", "entrada").eq("lead_id", args.lead).order("id").execute().data or [])
    linhas = [r for r in linhas_do_teste(lead, entradas, agora)
              if args.plataforma == "ambas" or r["platform"] == args.plataforma]
    if not linhas:
        _imprimir({"plano": [], "motivo": "nenhuma linha: lead desmarcado, sem clique na janela ou marcação velha"})
        return
    for linha in linhas:
        _imprimir({"plano": resumo_da_linha(linha, contato, agora)})
    if not args.enviar:
        _imprimir({"modo": "PLANO", "enviado": False})
        return
    for linha in linhas:
        mod = meta if linha["platform"] == "meta" else google
        res = mod.send(linha, contato)
        saida: dict[str, Any] = {"plataforma": linha["platform"], "ok": res.ok, "erro": res.error,
                                 "resposta": res.response}
        if res.ok and linha["platform"] == "meta" and args.gravar_fila:
            fila = linha_para_fila(linha, res.response, agora)
            sb.table("ad_conversions").upsert(fila, on_conflict="dedupe_key", ignore_duplicates=True).execute()
            saida["fila"] = "gravada como enviado (" + fila["dedupe_key"] + ")"
        _imprimir(saida)
    _imprimir({"modo": "ENVIADO EM TESTE", "codigo_teste": True})


if __name__ == "__main__":
    main()
