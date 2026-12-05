"""Conserto retroativo dos repasses do fluxo de botões da ValerIA (F2, 30/11/2026).

O repasse dos botões não criava card, não gravava `leads.segmento` nem responsável
(431 leads repassados desde 01/10/2026, 390 sem card). O código já foi corrigido em
`app/button_flow/effects.py`; este script cuida de quem ficou para trás, conforme as
decisões do Rafael (Canastra-Content-Creator/relatorios/crm-investigacao-2026-11-30/
DECISOES.md, itens 4 e 11):

  segmento  grava `leads.segmento` e `leads.assigned_to` em TODOS os repassados pelos
            botões desde 01/10/2026 que estejam sem um dos dois. Não cria card.
  cards     para os repasses feitos a partir de uma DATA FIXA (`--desde AAAA-MM-DD`, padrão
            31/10/2026, o começo dos "últimos 30 dias" da decisão de 30/11): leva o card ao
            funil do vendedor (move o que existir em funil de entrada, senão cria). A data é
            fixa de propósito: com "últimos 30 dias" a janela andava e, a cada dia de espera,
            mais leads da decisão ficavam sem card.
  presos    os leads parados em T_HUMANO, T_ADIADO ou T_SEM_CNPJ com a última mensagem
            sem resposta: IA desligada, humano no controle, card no funil do João,
            nota e evento de repasse com motivo "resgate". NÃO grava `metadata.handoff`
            (para não gerar conversão de anúncio de um lead antigo) e NÃO agenda o
            contato automático do João, a não ser com `--com-contato-automatico`.

NENHUM subcomando envia mensagem ao lead. Todos rodam em SIMULAÇÃO por padrão: listam o
que fariam e não escrevem nada. Só `--aplicar` grava.

`--saida <arquivo.jsonl>` guarda uma linha por lead com o que seria (ou foi) gravado e o VALOR
DE ANTES. É o único jeito de desfazer o `segmento` depois: sem esse arquivo não se sabe o que
era nulo. Guarde a saída da simulação e a da aplicação.

Onde roda: a imagem da API NÃO leva esta pasta (`backend/.dockerignore` exclui `scripts/`).
Na VPS, use o executor, que copia a pasta para dentro do contêiner da API e guarda a saída:

    scripts/f8/acerto.sh crm_f2_conserto_repasse_botoes segmento
    scripts/f8/acerto.sh crm_f2_conserto_repasse_botoes cards --desde 2026-10-31
    scripts/f8/acerto.sh crm_f2_conserto_repasse_botoes presos
    scripts/f8/acerto.sh crm_f2_conserto_repasse_botoes segmento --aplicar   # só com o ok do Rafael
"""
from __future__ import annotations

import argparse
import json
import logging
import os
import re
from collections import Counter
from datetime import datetime, timedelta, timezone

logger = logging.getLogger("crm_f2_conserto")

DESDE = "2026-10-01T03:00:00+00:00"      # 01/10/2026 00:00 em Brasília
# `cards`: data fixa do corte (dia em Brasília). A decisão 11 do Rafael, de 30/11/2026, foi
# "card para os repasses dos últimos 30 dias": 31/10/2026 em diante.
DESDE_CARDS = "2026-10-31"
_TZ_BR = timezone(timedelta(hours=-3))
PAGINA = 500
NOS_PRESOS = ("T_HUMANO", "T_ADIADO", "T_SEM_CNPJ")

_RAMO_DO_TERMINAL = {"T_HANDOFF_PL": "private_label", "T_HANDOFF_ARTHUR": "exportacao"}
# Cliques que dizem o ramo quando o estado é anterior a 12/11 (não tinha `ramo`).
_CLIQUES_DO_RAMO = {
    "atacado": {"negocio", "cafeteria", "loja", "ate30", "ate100", "mais100", "cnpj", "mei",
                "trocar", "segundo", "comecar", "dias15", "quantidade"},
    "private_label": {"marca", "tenho_marca", "criar_zero", "tenho_graos", "ate500",
                      "mais500", "dias30", "meses23"},
    "exportacao": {"exportacao", "europa", "eua", "asia", "america_latina",
                   "oriente_medio", "cnpj_proprio", "voces_exportam", "revender",
                   "representante"},
    "consumo": {"consumo", "duvida"},
}


def _sb():
    from app.db.supabase import get_supabase
    return get_supabase()


def inicio_do_dia(dia: str) -> datetime:
    """`AAAA-MM-DD` → 00:00 desse dia em Brasília."""
    if not re.fullmatch(r"\d{4}-\d{2}-\d{2}", dia or ""):
        raise ValueError(f"data inválida: {dia!r} (use AAAA-MM-DD)")
    ano, mes, d = (int(x) for x in dia.split("-"))
    return datetime(ano, mes, d, tzinfo=_TZ_BR)


class Registro:
    """Simulação guardada: uma linha JSON por lead, gravada na hora (um lote interrompido no
    meio deixa registrado o que já foi feito). Sem arquivo, não grava nada."""

    def __init__(self, caminho: str | None, comando: str, aplicado: bool):
        self.caminho, self.comando, self.aplicado = caminho, comando, aplicado
        if caminho:
            open(caminho, "w", encoding="utf-8").close()

    def anotar(self, lead_id: str, **campos) -> None:
        if not self.caminho:
            return
        linha = {"comando": self.comando, "lead_id": lead_id, "aplicado": self.aplicado,
                 "em": datetime.now(timezone.utc).isoformat(), **campos}
        with open(self.caminho, "a", encoding="utf-8") as f:
            f.write(json.dumps(linha, ensure_ascii=False, default=str) + "\n")


_SEM_REGISTRO = Registro(None, "", False)


def _responsavel_do_segmento(segmento: str | None) -> str | None:
    from app.leads.repasse import vendedor_do_repasse
    from app.leads.service import vendor_user_id_for_segment
    reserva = segmento != "exportacao"
    return vendor_user_id_for_segment(segmento) or vendedor_do_repasse(
        segmento=None, vendedor="Joao Bras" if reserva else "Arthur",
        reserva_joao=reserva)[0]


def _paginar(consulta_de) -> list[dict]:
    linhas: list[dict] = []
    inicio = 0
    while True:
        pagina = consulta_de().range(inicio, inicio + PAGINA - 1).execute().data or []
        linhas.extend(pagina)
        if len(pagina) < PAGINA:
            return linhas
        inicio += PAGINA


def repasses_dos_botoes(sb) -> dict[str, dict]:
    """Último repasse dos botões de cada lead desde 01/10: {lead_id: {conversation_id, at}}."""
    marcadores = _paginar(lambda: (
        sb.table("messages").select("lead_id, conversation_id, created_at")
        .eq("role", "system").gte("created_at", DESDE)
        .like("content", "[encaminhar_humano] Lead encaminhado%")
        .ilike("content", "%bot de bot%")
        .order("created_at").order("id")))
    ultimo: dict[str, dict] = {}
    for m in marcadores:
        if m.get("lead_id"):
            ultimo[m["lead_id"]] = {"conversation_id": m.get("conversation_id"),
                                    "at": m.get("created_at")}
    return ultimo


def ramo_da_conversa(sb, conversa: dict | None) -> str | None:
    """Ramo pelo estado; se o estado é antigo, pelos botões que o lead tocou."""
    estado = (conversa or {}).get("flow_state") or {}
    if isinstance(estado, dict):
        if estado.get("ramo"):
            return estado["ramo"]
        if estado.get("node") in _RAMO_DO_TERMINAL:
            return _RAMO_DO_TERMINAL[estado["node"]]
    if not (conversa or {}).get("id"):
        return None
    cliques = (sb.table("messages").select("metadata, created_at")
               .eq("conversation_id", conversa["id"]).eq("role", "user")
               .order("created_at", desc=True).limit(60).execute().data) or []
    for linha in cliques:                       # do mais novo para o mais velho
        payload = (linha.get("metadata") or {}).get("payload")
        for ramo, ids in _CLIQUES_DO_RAMO.items():
            if payload in ids:
                return ramo
    return None


def _lead(sb, lead_id: str) -> dict | None:
    linhas = (sb.table("leads").select("*").eq("id", lead_id).limit(1).execute().data) or []
    return linhas[0] if linhas else None


def _conversa(sb, conversation_id: str | None) -> dict | None:
    if not conversation_id:
        return None
    linhas = (sb.table("conversations").select("*").eq("id", conversation_id)
              .limit(1).execute().data) or []
    return linhas[0] if linhas else None


def _funil_do_card(sb, lead_id: str) -> str | None:
    """Nome do funil do card aberto do lead, ou None se não há card aberto."""
    from app.leads.service import get_open_deal
    deal = get_open_deal(lead_id)
    if not deal or not deal.get("pipeline_id"):
        return None
    p = (sb.table("pipelines").select("name").eq("id", deal["pipeline_id"])
         .limit(1).execute().data) or []
    return p[0]["name"] if p else "?"


def _curto(lead_id: str) -> str:
    return str(lead_id)[:8]


# ── segmento ────────────────────────────────────────────────────────────────
def cmd_segmento(sb, aplicar: bool, registro: Registro = _SEM_REGISTRO) -> Counter:
    from app.button_flow.effects import segmento_do_repasse
    from app.leads.service import update_lead

    conta: Counter = Counter()
    for lead_id, rep in repasses_dos_botoes(sb).items():
        lead = _lead(sb, lead_id)
        if not lead:
            conta["lead não encontrado"] += 1
            continue
        ramo = ramo_da_conversa(sb, _conversa(sb, rep["conversation_id"]))
        segmento = segmento_do_repasse(lead, ramo)
        responsavel = _responsavel_do_segmento(segmento)
        campos: dict = {}
        if segmento and not lead.get("segmento"):
            campos["segmento"] = segmento
        if responsavel and not lead.get("assigned_to"):
            campos["assigned_to"] = responsavel
        if not campos:
            conta["já completo" if segmento else "ramo desconhecido (não mexe)"] += 1
            continue
        conta[f"grava {'+'.join(sorted(campos))} ({segmento or 'sem segmento'})"] += 1
        registro.anotar(lead_id, antes={c: lead.get(c) for c in campos}, grava=campos)
        if aplicar:
            update_lead(lead_id, **campos)
    return conta


# ── cards ───────────────────────────────────────────────────────────────────
def cmd_cards(sb, aplicar: bool, desde: str = DESDE_CARDS,
              registro: Registro = _SEM_REGISTRO) -> Counter:
    from app.button_flow import effects
    from app.leads.repasse import vendedor_do_repasse
    from app.leads.service import SEGMENT_HANDOFF_PIPELINE

    corte = inicio_do_dia(desde)
    rotulo_do_corte = corte.strftime("%d/%m/%Y")
    os.environ["VALERIA_REPASSE_CRIA_CARD"] = "on"
    conta: Counter = Counter()
    for lead_id, rep in repasses_dos_botoes(sb).items():
        quando = datetime.fromisoformat(str(rep["at"]).replace("Z", "+00:00"))
        if quando.tzinfo is None:
            quando = quando.replace(tzinfo=timezone.utc)
        if quando < corte:
            conta[f"repasse antes de {rotulo_do_corte} (sem card, por decisão)"] += 1
            continue
        lead = _lead(sb, lead_id)
        if not lead or lead.get("opt_out"):
            conta["opt-out ou não encontrado (não mexe)"] += 1
            continue
        ramo = ramo_da_conversa(sb, _conversa(sb, rep["conversation_id"]))
        segmento = effects.segmento_do_repasse(lead, ramo)
        # Sem ramo com funil de vendedor (dúvida do consumo, pedido no menu): o card vai
        # para "João - Atacado" (Rodada 2, N4), igual ao repasse novo.
        destino = (SEGMENT_HANDOFF_PIPELINE.get(segmento or "")
                   or SEGMENT_HANDOFF_PIPELINE[effects.FUNIL_DE_QUEM_PEDE_HUMANO])
        funil = _funil_do_card(sb, lead_id)
        if funil and funil == destino:
            conta[f"já está em {destino}"] += 1
            continue
        if funil and not funil.startswith("Valeria - "):
            conta[f"card em '{funil}' (não mexe)"] += 1
            continue
        acao = (f"move de '{funil}' para '{destino}'" if funil and destino
                else f"cria card em '{destino or 'funil da categoria ' + str(segmento)}'")
        conta[acao] += 1
        registro.anotar(lead_id, acao=acao, antes={"funil": funil}, segmento=segmento,
                        repasse_em=str(rep["at"]))
        if aplicar:
            reserva = segmento != "exportacao"
            vid, nome = vendedor_do_repasse(
                segmento=None, vendedor="Joao Bras" if reserva else "Arthur",
                reserva_joao=reserva)
            ok = effects._levar_ao_quadro_do_vendedor(
                lead, segmento=segmento, vendedor_id=vid, vendedor=nome,
                motivo="bot de botões da ValerIA: card retroativo do repasse de "
                       f"{str(rep['at'])[:10]}")
            if not ok:
                conta["FALHA ao criar/mover (ver log)"] += 1
    return conta


# ── presos ──────────────────────────────────────────────────────────────────
def presos(sb) -> list[dict]:
    """Conversas da v1 em terminal sem repasse cuja última mensagem é do lead."""
    convs = _paginar(lambda: (
        sb.table("conversations").select("*")
        .eq("flow_state->>flow", "valeria_botoes_v1")
        .in_("flow_state->>node", list(NOS_PRESOS)).order("id")))
    saida = []
    for conv in convs:
        ultimas = (sb.table("messages").select("role, content, created_at")
                   .eq("conversation_id", conv["id"]).in_("role", ["user", "assistant"])
                   .order("created_at", desc=True).limit(1).execute().data) or []
        if ultimas and ultimas[0]["role"] == "user":
            saida.append({"conversa": conv, "ultima": ultimas[0]})
    return saida


def cmd_presos(sb, aplicar: bool, com_contato: bool,
               registro: Registro = _SEM_REGISTRO) -> Counter:
    from app.agent.handoff import handoff_system_marker
    from app.button_flow import effects
    from app.button_flow import valeria_resumo as resumo_lead
    from app.button_flow import valeria_runner as v1
    from app.conversations.service import update_conversation
    from app.leads import qualificado, repasse
    from app.leads.service import save_message, update_lead

    os.environ["VALERIA_REPASSE_CRIA_CARD"] = "on"
    conta: Counter = Counter()
    for item in presos(sb):
        conv, ultima = item["conversa"], item["ultima"]
        estado = conv.get("flow_state") or {}
        no = estado.get("node")
        lead = _lead(sb, conv.get("lead_id"))
        if not lead or lead.get("opt_out"):
            conta["opt-out ou não encontrado (não mexe)"] += 1
            continue
        if lead.get("human_control") is True:
            conta["já com humano no controle (não mexe)"] += 1
            continue
        ramo = ramo_da_conversa(sb, conv)
        segmento = effects.segmento_do_repasse(lead, ramo)
        conta[f"{no} → João ({segmento or 'sem segmento'})"] += 1
        print(f"  {_curto(lead['id'])}  {no:<11} {str(ultima['created_at'])[:10]}  "
              f"{(ultima.get('content') or '')[:70]!r}")
        registro.anotar(lead["id"], acao=f"resgate de {no}", conversation_id=conv["id"],
                        antes={"ai_enabled": lead.get("ai_enabled"),
                               "human_control": lead.get("human_control"),
                               "segmento": lead.get("segmento"),
                               "assigned_to": lead.get("assigned_to"), "node": no},
                        segmento=segmento)
        if not aplicar:
            continue
        vid, nome = repasse.vendedor_do_repasse(segmento=None, vendedor="Joao Bras")
        motivo = (f"{effects.FLUXO_VALERIA}: resgate — preso em {no} sem resposta desde "
                  f"{str(ultima['created_at'])[:10]}")
        update_lead(lead["id"], ai_enabled=False, human_control=True)
        effects._levar_ao_quadro_do_vendedor(
            lead, segmento=segmento, vendedor_id=vid, vendedor=nome, motivo=motivo)
        marcador = save_message(lead["id"], "system", handoff_system_marker(nome, motivo),
                                conversation_id=conv["id"])
        mid, mat = repasse.marcador_id_e_data(marcador)
        # Lead antigo: repassado, mas não "qualificado" (decisão 22).
        original = qualificado.registrar_qualificado
        qualificado.registrar_qualificado = lambda **_kw: False
        try:
            with repasse.motivo_do_repasse(
                    repasse.MOTIVO_PEDIU_VENDEDOR,
                    {"qualificado": False, "pediu_humano": True}):
                repasse.registrar_repasse(
                    lead_id=lead["id"], conversation_id=conv["id"], message_id=mid,
                    occurred_at=mat, source="button_flow", vendedor_id=vid, vendedor=nome,
                    segmento=segmento, motivo=motivo)
        finally:
            qualificado.registrar_qualificado = original
        digitados = v1._textos_digitados(conv["id"])
        resumo = resumo_lead.resumo(resumo_lead.respostas_do(estado), digitados, ramo,
                                    repasse.MOTIVO_PEDIU_VENDEDOR)
        effects.anotar(lead["id"], conv["id"],
                       f"➡️ [RESGATE p/ {nome}] {motivo}. {resumo}".strip())
        update_conversation(conv["id"], flow_state={
            **estado, "node": effects_destino(ramo), "resgate": str(ultima["created_at"])})
        if com_contato:
            effects._agendar_contato_do_vendedor(
                lead, conv["id"], vendedor_id=vid, vendedor=nome,
                fluxo=effects.FLUXO_VALERIA)
    return conta


def effects_destino(ramo: str | None) -> str:
    from app.button_flow import valeria_registry as reg
    return reg.HANDOFF_DO_RAMO.get(ramo or "", reg.HANDOFF_PADRAO)


def main(argv: list[str] | None = None) -> int:
    logging.basicConfig(level=logging.WARNING)
    ap = argparse.ArgumentParser(description=__doc__.split("\n\n")[0])
    ap.add_argument("comando", choices=("segmento", "cards", "presos"))
    ap.add_argument("--aplicar", action="store_true",
                    help="grava de verdade (sem isto, só simula)")
    ap.add_argument("--desde", default=DESDE_CARDS, metavar="AAAA-MM-DD",
                    help="cards: data fixa do corte, dia em Brasília "
                         f"(padrão {DESDE_CARDS}, decisão de 30/11/2026)")
    ap.add_argument("--saida", metavar="ARQUIVO.jsonl",
                    help="guarda uma linha por lead com o que seria gravado e o valor de antes")
    ap.add_argument("--com-contato-automatico", action="store_true",
                    help="presos: agenda também o template do João (envia mensagem)")
    args = ap.parse_args(argv)
    try:
        inicio_do_dia(args.desde)
    except ValueError as exc:
        ap.error(str(exc))

    sb = _sb()
    registro = Registro(args.saida, args.comando, args.aplicar)
    modo = "APLICANDO" if args.aplicar else "SIMULAÇÃO (nada é gravado)"
    print(f"== {args.comando}: {modo} ==")
    if args.comando == "segmento":
        conta = cmd_segmento(sb, args.aplicar, registro)
    elif args.comando == "cards":
        conta = cmd_cards(sb, args.aplicar, args.desde, registro)
    else:
        conta = cmd_presos(sb, args.aplicar, args.com_contato_automatico, registro)
    for chave, n in sorted(conta.items(), key=lambda kv: -kv[1]):
        print(f"{n:>5}  {chave}")
    print(f"{sum(conta.values()):>5}  total")
    if args.saida:
        print(f"simulação guardada em {args.saida}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
