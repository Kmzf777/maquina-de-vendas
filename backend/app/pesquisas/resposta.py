"""Gancho da resposta à pesquisa de perda e ao NPS (S17, H118, 16/12/2026).

Chamado pelo inbound (`buffer/processor.py`) depois do opt-out determinístico e antes dos
fluxos de botões e da IA. Devolve True quando CONSUMIU a mensagem (o turno acaba ali e a IA
não responde por cima); False quando a mensagem segue o caminho normal.

A pesquisa aberta (`gravacao.pesquisa_aberta`) é o estado; só vale a resposta que chega no
mesmo número que enviou a pesquisa (perda: João; NPS: Valéria).

  perda  `pesquisa_perda.decidir` no nó atual. Casou: grava e manda a próxima mensagem (lista
         de motivos com o botão "Ver opções", ou botões, ou o agradecimento). Não casou
         (texto livre): nada é consumido, a conversa segue para o João.
  NPS    esperando a nota: com nota, grava e responde pela Valéria (pergunta do segmento);
         sem nota, fecha a pesquisa com o texto como comentário e segue o fluxo normal.
         Esperando o comentário: grava e consome, sem resposta automática.

Falha de envio nunca derruba o inbound: o que foi gravado fica, e a mensagem é registrada no
log. "Parar mensagens" já foi tratado antes pelo opt-out; aqui só fecha a pesquisa.
"""
from __future__ import annotations

import logging
from datetime import datetime, timezone
from zoneinfo import ZoneInfo

from app.button_flow import pesquisa_perda as pp
from app.pesquisas import gravacao, nps
from app.pesquisas.gravacao import NO_COMENTARIO, NO_NOTA

logger = logging.getLogger(__name__)
_SP = ZoneInfo("America/Sao_Paulo")

_canal_por_template: dict[str, str | None] = {}


def _primeiro_nome(lead: dict) -> str:
    return ((lead.get("name") or "").split() or [""])[0]


def _mesmo_canal(pesquisa: dict, canal: dict) -> bool:
    """A mensagem chegou pelo número que enviou a pesquisa (o canal onde o template está)?"""
    template = pesquisa.get("template") or ""
    if template not in _canal_por_template:
        from app.db.supabase import get_supabase
        from app.pesquisas.envio import _canal_do_template
        _canal_por_template[template] = _canal_do_template(get_supabase(), template)[0]
    return bool(_canal_por_template[template]) and _canal_por_template[template] == canal.get("id")


def _no_horario() -> bool:
    from app.button_flow.valeria_politica import vendedor_atende_agora
    return vendedor_atende_agora()


def _quando() -> str:
    from app.button_flow.valeria_politica import quando_o_vendedor_chama
    return pp.quando_do_joao(quando_o_vendedor_chama())


_MESES = ("janeiro", "fevereiro", "março", "abril", "maio", "junho", "julho", "agosto",
          "setembro", "outubro", "novembro", "dezembro")


def _dia_por_extenso(quando: datetime) -> str:
    local = quando.astimezone(_SP)
    return f"no dia {local.day} de {_MESES[local.month - 1]}"


def _volta_se_recesso(agora: datetime) -> datetime | None:
    """A volta do João, se agora OU o próximo horário dele cai no recesso (H120–H122).

    O próximo horário importa: às 16h30 de 23/12 a política diria "amanhã", e amanhã é 24/12.
    A data é a do recesso da S3b (`app.follow_up.recesso`); aqui não há data escrita.
    """
    from app.follow_up import recesso
    try:
        from app.follow_up.service import _clamp_janela_joao
        if recesso.em_recesso(agora) or recesso.em_recesso(_clamp_janela_joao(agora)):
            return recesso.volta_do_recesso()
        return None
    except Exception as exc:  # janela ilegível: o recesso puro ainda vale
        logger.error("[PESQUISA] janela do João ilegível no recesso: %s", exc)
        return recesso.RECESSO_FIM if recesso.em_recesso(agora) else None


def _persistir(lead: dict, canal: dict, texto: str, envio: dict | None) -> None:
    """Grava na conversa o que a pesquisa mandou, para o João ver a troca inteira."""
    try:
        from app.conversations.service import get_or_create_conversation
        from app.conversations.service import save_message as save_message_conv
        from app.whatsapp.meta import extract_wamid
        conversa = get_or_create_conversation(lead["id"], canal["id"])
        save_message_conv(conversation_id=conversa["id"], lead_id=lead["id"], role="assistant",
                          content=texto, sent_by="followup", wamid=extract_wamid(envio))
    except Exception as exc:
        logger.error("[PESQUISA] mensagem da pesquisa não gravada na conversa (lead %s): %s",
                     lead.get("id"), exc)


async def _enviar(provider, lead: dict, canal: dict, decisao: pp.Decisao) -> None:
    from app.leads.service import resolve_send_target
    destino = resolve_send_target(lead, lead.get("phone") or "")
    mensagens = list(decisao.mensagens)
    for i, texto in enumerate(mensagens):
        ultima = i == len(mensagens) - 1
        try:
            if ultima and decisao.botoes and decisao.lista:
                envio = await provider.send_interactive_list(
                    destino, texto, pp.LISTA_BOTAO,
                    [(f"{pp.FLOW_ID}|{o.id}", o.titulo, "") for o in decisao.botoes])
            elif ultima and decisao.botoes:
                envio = await provider.send_interactive_buttons(
                    destino, texto, [(f"{pp.FLOW_ID}|{o.id}", o.titulo) for o in decisao.botoes])
            else:
                envio = await provider.send_text(destino, texto)
        except Exception as exc:
            logger.error("[PESQUISA] envio da pesquisa de perda falhou (lead %s): %s", lead.get("id"), exc)
            return
        _persistir(lead, canal, texto, envio)


async def _perda(pesquisa: dict, lead: dict, canal: dict, texto: str, provider,
                 agora: datetime | None = None) -> bool:
    volta = _volta_se_recesso(agora or datetime.now(timezone.utc))
    if volta is not None:   # recesso: nada de "em seguida" nem "amanhã"
        no_horario, quando = False, _dia_por_extenso(volta)
    else:
        no_horario, quando = _no_horario(), _quando()
    decisao = pp.decidir(pesquisa.get("no_atual") or pp.NO_INICIO, payload=texto, titulo=texto,
                         texto=texto, nome=_primeiro_nome(lead), no_horario=no_horario,
                         quando=quando)
    if decisao.ao_humano:
        return False  # texto livre: o João lê e responde
    gravacao.gravar_perda(pesquisa, decisao)
    if decisao.saiu:
        return False  # o opt-out já foi gravado antes; nada a responder
    await _enviar(provider, lead, canal, decisao)
    return True


async def _nps(pesquisa: dict, lead: dict, canal: dict, texto: str, provider) -> bool:
    no = pesquisa.get("no_atual")
    if no == NO_COMENTARIO:
        gravacao.gravar_comentario(pesquisa, texto)
        return True
    if no != NO_NOTA:
        return False
    nota = nps.ler_nota(texto)
    if nota is None:
        gravacao.gravar_comentario(pesquisa, texto)  # fecha; a conversa segue normal
        return False
    gravacao.gravar_nota(pesquisa, nota)
    try:
        resposta_texto = nps.resposta(nota, _primeiro_nome(lead), pesquisa.get("segmento") or "")
    except ValueError:
        logger.error("[PESQUISA] NPS %s sem segmento válido: nota gravada, sem resposta", pesquisa.get("id"))
        return True
    try:
        from app.leads.service import resolve_send_target
        envio = await provider.send_text(resolve_send_target(lead, lead.get("phone") or ""), resposta_texto)
        _persistir(lead, canal, resposta_texto, envio)
    except Exception as exc:
        logger.error("[PESQUISA] resposta do NPS não enviada (lead %s): %s", lead.get("id"), exc)
    return True


async def tratar_resposta(lead: dict, conversation: dict, channel: dict, texto: str | None, *,
                          provider, agora: datetime | None = None) -> bool:
    """True = a mensagem era resposta de pesquisa e foi consumida aqui."""
    if not lead or not lead.get("id") or not (texto or "").strip():
        return False
    # Com as duas pesquisas desligadas, nenhuma consulta por mensagem que chega. Desligar no
    # meio deixa as pesquisas abertas sem leitura (fecham em 7 dias como "sem resposta").
    from app.pesquisas.envio import TIPO_NPS, TIPO_PERDA, ligada
    if not (ligada(TIPO_PERDA) or ligada(TIPO_NPS)):
        return False
    pesquisa = gravacao.pesquisa_aberta(lead["id"], agora=agora)
    if not pesquisa or not _mesmo_canal(pesquisa, channel or {}):
        return False
    texto = texto.strip()
    if pesquisa.get("tipo") == "perda":
        return await _perda(pesquisa, lead, channel, texto, provider, agora)
    if pesquisa.get("tipo") == "nps":
        return await _nps(pesquisa, lead, channel, texto, provider)
    return False
