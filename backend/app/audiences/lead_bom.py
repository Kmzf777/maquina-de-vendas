"""Públicos "Lead bom – Atacado" e "Lead bom – PL" na Meta e no Google (S5, decisões H77 de
08/12/2026 e 22 B de 09/12/2026; pedido T5 da Tati: base para público semelhante e remarketing).

Roda dentro da rodada diária do sincronizador (`service.run`), depois dos públicos de compradores
e num `try` próprio: uma falha aqui não para os outros.

- Quem entra: `leads.lead_bom = true` com `segmento` atacado (→ Atacado) ou private_label (→ PL).
  Sem segmento, consumo ou exportação: fora (contado em `contagem`).
- Identificadores: celular e e-mail do lead (em hash), nome, cidade, UF e CEP do cadastro.
- Quem sai: desmarcado, segmento trocado ou sem contato; sai só o que o próprio job enviou.
- O job NUNCA cria público. Manda só para o ID em `META_AUDIENCE_LEAD_BOM_ATACADO_ID` /
  `META_AUDIENCE_LEAD_BOM_PL_ID` (Meta) e `GOOGLE_AUDIENCE_LEAD_BOM_ATACADO_ID` /
  `GOOGLE_AUDIENCE_LEAD_BOM_PL_ID` (Google, Customer Match pela Data Manager API). Público sem ID
  é pulado: não chama a plataforma nem grava rodada.
- Meta: público comum (não é por valor), linhas sem `LOOKALIKE_VALUE` (schema `SCHEMA_ID`).
- Google: mesmos identificadores dos públicos de compradores; `--dry-run` só valida.
"""
from __future__ import annotations

import asyncio
import logging
import os
from datetime import datetime, timezone
from typing import Any

from app.audiences import diff
from app.audiences import normalize as n
from app.audiences.types import Audience, Pessoa

logger = logging.getLogger(__name__)

PUBLICOS = (
    ("meta_lead_bom_atacado", "meta", "atacado", "META_AUDIENCE_LEAD_BOM_ATACADO_ID"),
    ("meta_lead_bom_pl", "meta", "pl", "META_AUDIENCE_LEAD_BOM_PL_ID"),
    ("google_lead_bom_atacado", "google", "atacado", "GOOGLE_AUDIENCE_LEAD_BOM_ATACADO_ID"),
    ("google_lead_bom_pl", "google", "pl", "GOOGLE_AUDIENCE_LEAD_BOM_PL_ID"),
)
_SEGMENTO = {"atacado": "atacado", "private_label": "pl"}

# A Meta não deixa criar lista vazia: ao criar "Lead bom – Atacado/PL" (10/12/2026) a Tati subiu um
# telefone inventado, só na coluna PHONE. O job não substitui a lista (acrescenta e tira só o que ele
# mesmo mandou), então tira esse número a cada rodada; tirar um número que já saiu não faz nada.
TELEFONES_DE_TESTE = ("5534900000000",)


def _hash_teste(telefone: str) -> str:
    from app.conversions.hashing import meta_phone_hash
    return meta_phone_hash(telefone) or ""
_ERRO_MAX = 1000


def publicos() -> list[Audience]:
    out = []
    for key, plataforma, seg, env in PUBLICOS:
        aid = (os.getenv(env) or "").strip()
        if aid:
            out.append(Audience(key, plataforma, seg, aid))
    return out


def montar_pessoa(lead: dict[str, Any]) -> Pessoa | None:
    if lead.get("lead_bom") is not True:
        return None
    seg = _SEGMENTO.get(lead.get("segmento") or "")
    if not seg:
        return None
    celulares = [c for c in [n.celular_br(lead.get("phone"))] if c]
    emails = [e for e in [n.email(lead.get("email"))] if e]
    if not celulares and not emails:
        return None
    nome, sobrenome = n.nome_sobrenome(lead.get("name"))
    return Pessoa(lead_id=str(lead["id"]), pl=seg == "pl", atacado=seg == "atacado", celulares=celulares,
                  emails=emails, nome=nome, sobrenome=sobrenome, cidade=n.cidade(lead.get("municipio")),
                  uf=n.uf(lead.get("uf")), cep=n.cep(lead.get("cep")), valor=0.0)


def contar(leads: list[dict[str, Any]]) -> dict[str, int]:
    c = {"marcados": 0, "atacado": 0, "pl": 0, "sem_segmento": 0, "outro_segmento": 0, "sem_contato": 0}
    for l in leads:
        if l.get("lead_bom") is not True:
            continue
        c["marcados"] += 1
        seg = l.get("segmento")
        if not seg:
            c["sem_segmento"] += 1
        elif seg not in _SEGMENTO:
            c["outro_segmento"] += 1
        elif montar_pessoa(l) is None:
            c["sem_contato"] += 1
        else:
            c[_SEGMENTO[seg]] += 1
    return c


def _agora_iso() -> str:
    return datetime.now(timezone.utc).isoformat()


async def _gravar(store, key: str, atuais: dict, saem: set[str]) -> None:
    quando = _agora_iso()
    if atuais:
        await asyncio.to_thread(store.upsert_membros, key, [
            {"ident_hash": h, "ident": v[0], "lead_id": v[1], "ultimo_envio": quando} for h, v in atuais.items()])
    if saem:
        await asyncio.to_thread(store.marcar_removidos, key, sorted(saem), quando)


async def _google(aud: Audience, pessoas: list[Pessoa], dry_run: bool, store, google_mod) -> dict[str, Any]:
    """Mesma lógica de `service._google` (compradores), num público de lead bom."""
    atuais: dict[str, tuple[dict, str]] = {}
    for p in pessoas:
        for ident in google_mod.identificadores(p):
            atuais[diff.ident_hash(ident)] = (ident, p.lead_id)
    ativos = await asyncio.to_thread(store.membros_ativos, aud.key)
    _, saem = diff.diff_identificadores(set(ativos), set(atuais))
    membros = [m for m in (google_mod.build_member(p) for p in pessoas) if m["userData"]["userIdentifiers"]]
    resp_ingest: list = []
    if membros:
        resp_ingest = await asyncio.to_thread(google_mod.ingest, aud.audience_id, membros, validate_only=dry_run)
    resp_remove: list = []
    if saem:
        resp_remove = await asyncio.to_thread(google_mod.remove, aud.audience_id,
                                              [google_mod.remove_member(ativos[h]) for h in sorted(saem)],
                                              validate_only=dry_run)
    if not dry_run:
        await _gravar(store, aud.key, atuais, saem)
    return {"linhas_enviadas": len(membros), "removidos": len(saem),
            "api_response": {"ingest": resp_ingest, "remove": resp_remove}}


async def _um_publico(aud: Audience, pessoas: list[Pessoa], dry_run: bool, store, meta_mod) -> dict[str, Any]:
    atuais: dict[str, tuple[dict, str, list]] = {}
    for p in pessoas:
        for row in meta_mod.build_rows([p]):
            ident = meta_mod.identidade(row)          # sem o valor: público comum
            atuais[diff.ident_hash({"row": ident})] = ({"row": ident}, p.lead_id, ident)
    ativos = await asyncio.to_thread(store.membros_ativos, aud.key)
    _, saem = diff.diff_identificadores(set(ativos), set(atuais))
    if dry_run:
        resp = await asyncio.to_thread(meta_mod.check_audience, aud.audience_id)
        return {"linhas_enviadas": len(atuais), "removidos": len(saem), "api_response": {"audience": resp}}
    from app.audiences.meta import SCHEMA_ID
    resp_add = resp_rem = None
    if atuais:
        resp_add = await asyncio.to_thread(meta_mod.add_users, aud.audience_id,
                                           [v[2] for v in atuais.values()], schema=SCHEMA_ID)
    if saem:
        resp_rem = await asyncio.to_thread(meta_mod.remove_users, aud.audience_id,
                                           [ativos[h]["row"] for h in sorted(saem)])
    await _gravar(store, aud.key, {h: v[:2] for h, v in atuais.items()}, saem)
    resp_teste: Any = None
    try:
        resp_teste = await asyncio.to_thread(meta_mod.remove_users, aud.audience_id,
                                             [[_hash_teste(t)] for t in TELEFONES_DE_TESTE], schema=["PHONE"])
    except Exception as exc:  # noqa: BLE001 — não derruba o público
        logger.warning("audiences: %s: falha ao tirar o telefone de teste: %s", aud.key, exc)
        resp_teste = {"erro": (str(exc) or type(exc).__name__)[:_ERRO_MAX]}
    return {"linhas_enviadas": len(atuais), "removidos": len(saem),
            "api_response": {"add": resp_add, "remove": resp_rem, "remove_teste": resp_teste}}


async def sincronizar(*, run_id: str, trigger: str, dry_run: bool, store, meta_mod,
                      google_mod=None) -> tuple[dict, dict]:
    """Devolve `(resumo_do_lead_bom, por_publico)`."""
    pubs = publicos()
    if not pubs:
        return {"configurado": False}, {}
    try:
        leads = await asyncio.to_thread(store.leads_lead_bom)
    except Exception as exc:  # noqa: BLE001 — banco sem a coluna, rede: não para os compradores
        logger.warning("audiences: lead bom: falha ao ler os leads: %s", exc)
        return {"configurado": True, "erro": (str(exc) or type(exc).__name__)[:_ERRO_MAX]}, {}
    pessoas = [p for p in (montar_pessoa(l) for l in leads) if p]
    por_publico: dict[str, dict] = {}
    for aud in pubs:
        iniciado = _agora_iso()
        seg = [p for p in pessoas if (p.pl if aud.segment == "pl" else p.atacado)]
        info: dict[str, Any] = {"pessoas": len(seg), "com_celular": sum(1 for p in seg if p.celulares),
                                "com_email": sum(1 for p in seg if p.emails), "linhas_enviadas": None,
                                "removidos": None, "api_response": None, "erro": None}
        try:
            if aud.platform == "google":
                if google_mod is None:
                    from app.audiences import google as google_mod
                info.update(await _google(aud, seg, dry_run, store, google_mod))
            else:
                info.update(await _um_publico(aud, seg, dry_run, store, meta_mod))
        except Exception as exc:  # noqa: BLE001
            logger.warning("audiences: falha em %s: %s", aud.key, exc)
            info["erro"] = (str(exc) or type(exc).__name__)[:_ERRO_MAX]
        row = {"run_id": run_id, "trigger": trigger, "dry_run": dry_run, "audience_key": aud.key,
               "platform": aud.platform, "audience_id": aud.audience_id, **info,
               "iniciado_em": iniciado, "terminado_em": _agora_iso()}
        try:
            await asyncio.to_thread(store.registrar_run, row)
        except Exception:  # noqa: BLE001
            logger.warning("audiences: falha ao registrar run de %s", aud.key, exc_info=True)
        por_publico[aud.key] = {k: info[k] for k in
                                ("pessoas", "com_celular", "com_email", "linhas_enviadas", "removidos", "erro")}
    return {"configurado": True, "contagem": contar(leads)}, por_publico
