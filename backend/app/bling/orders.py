"""Montagem e criacao do pedido de venda no Bling, e projecao em `sales`.

Campos obrigatorios do POST /pedidos/vendas (OpenAPI v3): contato.id, data,
dataSaida, dataPrevista, itens[] e parcelas[]. O contato PRECISA existir antes.

Dinheiro e tratado em Decimal do inicio ao fim. Float acumula erro de
arredondamento e a soma das parcelas precisa fechar EXATAMENTE com o total —
um centavo de diferenca e recusa do Bling.
"""
import logging
from datetime import datetime, timedelta, timezone
from decimal import ROUND_HALF_UP, Decimal

from app.bling import config
from app.bling.alertas import alertar
from app.bling.errors import BlingValidationError

logger = logging.getLogger(__name__)

_CENT = Decimal("0.01")


def _dec(value) -> Decimal:
    return Decimal(str(value or 0))


def _money(value: Decimal) -> Decimal:
    return value.quantize(_CENT, rounding=ROUND_HALF_UP)


def parse_terms(raw: str | None) -> list[int]:
    """"30/60/90" -> [30, 60, 90]. Vazio ou nao numerico -> [0] (a vista)."""
    if not raw:
        return [0]
    partes = [p.strip() for p in str(raw).replace(",", "/").split("/")]
    dias = [int(p) for p in partes if p.isdigit()]
    return dias or [0]


def item_total(item: dict) -> Decimal:
    bruto = _dec(item["quantidade"]) * _dec(item["valor_unitario"])
    desconto = _dec(item.get("desconto_percentual"))
    return _money(bruto * (Decimal("1") - desconto / Decimal("100")))


def order_total(itens: list[dict]) -> Decimal:
    return _money(sum((item_total(i) for i in itens), Decimal("0")))


def apply_discount(total: Decimal, discount: dict | None) -> Decimal:
    """Total LIQUIDO: o desconto de cabecalho reduz o que sera parcelado.

    O Bling aceita 'REAL' (valor absoluto) e 'PERCENTUAL' (% sobre o total dos
    itens). Parcelar o bruto cobraria do cliente mais do que o pedido vale — e
    gravaria receita inflada em `sales.value`. Desconto maior que o total deixa
    o liquido negativo de proposito: a guarda de `build_installments` recusa e o
    valor negativo aparece na mensagem, em vez de virar zero silencioso.
    """
    if not discount:
        return total
    valor = _dec(discount.get("valor"))
    if valor <= 0:
        return total
    if str(discount.get("unidade") or "REAL").upper() == "PERCENTUAL":
        return _money(total * (Decimal("1") - valor / Decimal("100")))
    return _money(total - valor)


def product_summary(itens: list[dict]) -> str:
    """Resumo derivado para `sales.product`, que continua NOT NULL e alimenta a busca."""
    if not itens:
        return "Pedido Bling"
    primeiro = itens[0].get("descricao") or "Item"
    if len(itens) == 1:
        return primeiro
    return f"{primeiro} +{len(itens) - 1} itens"


def build_installments(total: Decimal, terms: list[int], method_id: int | None,
                       sold_at: str) -> list[dict]:
    """Divide o total nas parcelas. A ULTIMA absorve o resto do arredondamento."""
    if not method_id:
        raise BlingValidationError(
            "forma de pagamento e obrigatoria",
            type_="MISSING_REQUIRED_FIELD_ERROR", status=422,
        )
    if not terms:
        raise BlingValidationError(
            "informe ao menos um prazo de pagamento",
            type_="MISSING_REQUIRED_FIELD_ERROR", status=422,
        )

    n = len(terms)
    valor_base = _money(total / Decimal(n))
    valor_ultima = _money(total - valor_base * Decimal(n - 1))

    # Sem centavos suficientes a divisao produz parcela invalida, de DUAS formas
    # distintas — as duas precisam ser barradas:
    #   valor_base == 0   -> 0,03 em 12x = onze parcelas de ZERO e uma de 0,03;
    #   valor_ultima <= 0 -> 0,06 em 4x  = 0,02+0,02+0,02+0,00 (a base arredonda
    #                        para cima e nao sobra nada), e 0,02 em 4x chega a
    #                        ficar NEGATIVA.
    # O Bling recusaria, mas com um erro que nao menciona parcelas; recusar aqui
    # diz ao vendedor exatamente qual e o problema.
    if valor_base <= 0 or valor_ultima <= 0:
        valor_brl = f"{total:.2f}".replace(".", ",")  # so o numero vira virgula
        raise BlingValidationError(
            f"nao e possivel dividir R$ {valor_brl} em {n} parcelas: "
            "alguma parcela ficaria sem valor",
            type_="VALIDATION_ERROR", status=422,
        )

    base = datetime.strptime(sold_at, "%Y-%m-%d").date()
    parcelas = []
    for i, dias in enumerate(terms):
        # Fecha exato: o resto de 100/3 vai para a ultima parcela.
        valor = valor_base if i < n - 1 else valor_ultima
        parcelas.append({
            "dataVencimento": (base + timedelta(days=int(dias))).isoformat(),
            "valor": float(valor),
            "formaPagamento": {"id": int(method_id)},
        })
    return parcelas


def order_net_total(itens: list[dict], discount: dict | None,
                    freight=0) -> Decimal:
    """Total que o cliente paga: itens - desconto de cabecalho + frete.

    Existe como funcao propria porque TRES lugares precisam do mesmo numero e
    ja divergiram uma vez: as parcelas do payload, o `sales.value` gravado no
    CRM, e o total que o orcamento mostrou ao cliente antes de virar pedido.

    A ordem importa e nao e arbitraria: o desconto de cabecalho e negociado
    sobre a mercadoria, entao ele incide ANTES do frete. Somar o frete primeiro
    faria o desconto comer parte dele e o cliente pagaria menos frete do que
    foi combinado — diferenca que so aparece na conferencia do financeiro.
    """
    return _money(apply_discount(order_total(itens), discount) + _dec(freight))


def build_order_payload(*, contact_id: int, sold_at: str, itens: list[dict],
                        payment: dict, seller_id: int | None,
                        store_id: int | None = None, situacao_id: int | None = None,
                        discount: dict | None = None, notes: str = "",
                        internal_notes: str = "", freight=0,
                        freight_mode: int | None = None) -> dict:
    """Monta o corpo do POST /pedidos/vendas.

    `freight`/`freight_mode` sao opcionais e o default reproduz byte a byte o
    pedido que o registro de venda ja emite hoje — a venda avulsa nao tem campo
    de frete. Quem os usa e a conversao de orcamento em venda: o orcamento fecha
    com frete no total e o cliente aceita ESSE numero, entao o pedido tem que
    nascer com ele, ou a nota sai a menor que o combinado.

    `store_id`/`situacao_id` chegam como PARAMETROS — a funcao nao le mais
    config/env direto. A segunda conta Bling pode ter loja e situacao padrao
    DIFERENTES da conta default; quem resolve isso por conta e o chamador, via
    `config.account(account)`. Manter a funcao pura (sem ler env) e o que a
    torna testavel sem monkeypatch de ambiente — como ja e o resto do modulo.
    """
    if not itens:
        raise BlingValidationError(
            "o pedido precisa de pelo menos um item",
            type_="MISSING_REQUIRED_FIELD_ERROR", status=422,
        )

    # Produto do CRM sem mapeamento no Bling faria int(None) estourar TypeError
    # la embaixo — 500 opaco em vez de 422 legivel. A mensagem cita a descricao
    # porque o vendedor precisa saber QUAL produto esta sem vinculo.
    sem_vinculo = [str(i.get("descricao") or "item sem descricao")
                   for i in itens if not i.get("bling_product_id")]
    if sem_vinculo:
        raise BlingValidationError(
            "produto sem vinculo com o Bling: " + ", ".join(sem_vinculo),
            type_="MISSING_REQUIRED_FIELD_ERROR", status=422,
        )

    # As parcelas dividem o LIQUIDO. O desconto de cabecalho e aplicado antes de
    # parcelar, senao a soma das parcelas fica maior que o total do pedido; e o
    # frete entra depois dele, porque tambem e cobrado do cliente.
    total = order_net_total(itens, discount, freight)
    payload: dict = {
        "contato": {"id": int(contact_id)},
        # O Bling exige as tres datas; sem prazo de entrega definido no CRM,
        # todas recebem a data da venda.
        "data": sold_at,
        "dataSaida": sold_at,
        "dataPrevista": sold_at,
        "itens": [
            {
                "produto": {"id": int(i["bling_product_id"])},
                "codigo": i.get("codigo") or "",
                "unidade": i.get("unidade") or "UN",
                "descricao": i["descricao"],
                "quantidade": float(_dec(i["quantidade"])),
                "valor": float(_dec(i["valor_unitario"])),
                "desconto": float(_dec(i.get("desconto_percentual"))),
            }
            for i in itens
        ],
        "parcelas": build_installments(
            total, payment.get("terms") or [0], payment.get("method_id"), sold_at
        ),
    }

    if seller_id:
        payload["vendedor"] = {"id": int(seller_id)}
    if store_id:
        payload["loja"] = {"id": store_id}
    if situacao_id:
        payload["situacao"] = {"id": situacao_id}
    if discount and _dec(discount.get("valor")) > 0:
        payload["desconto"] = {
            "valor": float(_dec(discount["valor"])),
            "unidade": discount.get("unidade") or "REAL",
        }
    # `fretePorConta` e o nome no pedido de venda. A proposta comercial chama o
    # MESMO enum de `freteModalidade` — trocar um pelo outro nao da erro, o
    # Bling so ignora o campo desconhecido e o pedido nasce sem modalidade.
    # Frete zero nao gera o bloco nem quando a modalidade foi escolhida: um
    # `transporte` com valor zero polui o pedido e aparece na nota.
    if _dec(freight) > 0:
        transporte: dict = {"frete": float(_money(_dec(freight)))}
        if freight_mode is not None:
            transporte["fretePorConta"] = int(freight_mode)
        payload["transporte"] = transporte
    if notes:
        payload["observacoes"] = notes
    if internal_notes:
        payload["observacoesInternas"] = internal_notes
    return payload


async def update_order(client, *, order_id: int, contact_id: int, sold_at: str,
                       itens: list[dict], payment: dict, seller_id: int | None,
                       notes: str, freight=0, freight_mode: int | None = None,
                       account: str = config.DEFAULT_ACCOUNT) -> dict:
    """Altera o pedido no Bling. Reaproveita o mesmo payload do POST — o Bling
    nao tem formato separado para alteracao.

    Nao trata a recusa: quem chama e que decide o que fazer com ela. A
    distincao importa — recusa de validacao (pedido ja faturado, tipicamente)
    e decisao de negocio (o CRM segue com a edicao e marca divergencia), erro
    transitorio e retentativa. Por isso esta funcao tambem nao toca `sales`:
    diferente de `create_order`, nao ha projecao aqui para nao acoplar a
    chamada ao Bling com a decisao — que e do chamador — de gravar a mudanca
    no CRM mesmo quando o ERP recusa.

    `account` resolve loja/situacao da CONTA (abaixo) — nao decide para qual
    conta Bling o PUT vai. Isso e do `client` recebido, e precisa ser o mesmo
    account: um `client` da conta 1 com `account="secundaria"` aqui gravaria
    loja/situacao da conta 2 num pedido que fisicamente esta na conta 1.

    `freight`/`freight_mode` precisam vir de novo a cada PUT: o Bling substitui
    o pedido inteiro, entao um PUT sem frete apaga o `transporte` que o POST
    gravou e as parcelas voltam a fechar so com os itens.
    """
    conta = config.account(account)
    payload = build_order_payload(
        contact_id=contact_id, sold_at=sold_at, itens=itens,
        payment=payment, seller_id=seller_id, notes=notes,
        store_id=conta.store_id, situacao_id=conta.situacao_id,
        freight=freight, freight_mode=freight_mode,
    )
    return await client.put(f"/pedidos/vendas/{order_id}", payload)


# --------------------------------------------------------------------------
# Criacao e projecao em sales
# --------------------------------------------------------------------------
import asyncio  # noqa: E402 — agrupado aqui para manter as funcoes puras acima isoladas

from app.db.supabase import get_supabase  # noqa: E402


def _map_bling_items(pedido: dict) -> list[dict]:
    """Traduz itens do pedido do Bling para linhas de `sale_items`."""
    saida = []
    for ordem, item in enumerate(pedido.get("itens") or []):
        quantidade = _dec(item.get("quantidade"))
        valor = _dec(item.get("valor"))
        desconto = _dec(item.get("desconto"))
        total = _money(quantidade * valor * (Decimal("1") - desconto / Decimal("100")))
        saida.append({
            "bling_product_id": (item.get("produto") or {}).get("id"),
            "codigo": item.get("codigo") or None,
            "descricao": item.get("descricao") or "Item",
            "quantidade": float(quantidade),
            "valor_unitario": float(valor),
            "desconto_percentual": float(desconto),
            "total": float(total),
            "ordem": ordem,
        })
    return saida


def pedido_tem_kit(pedido: dict) -> bool:
    """O pedido do Bling tem ALGUM item de kit degustação (os quatro ids de `follow_up/kit.py`)?

    Decisões G1 (04/12) e E2 (05/12/2026) do Rafael: "qualquer venda que tenha um kit degustação"
    não fecha o card como Ganho e não abre a Reposição, mesmo com outro produto junto. A venda é
    gravada normalmente; é de `sales` que a compra segue para a Meta e o Google.
    """
    from app.follow_up.kit import venda_e_kit
    return venda_e_kit(_map_bling_items(pedido))


def _insert_sale(row: dict) -> str:
    res = get_supabase().table("sales").insert(row).execute()
    return (getattr(res, "data", None) or [{}])[0].get("id")


def _insert_items(sale_id: str, itens: list[dict]) -> None:
    if not itens:
        return
    linhas = [{**i, "sale_id": sale_id} for i in itens]
    get_supabase().table("sale_items").insert(linhas).execute()


# Key do stage "Fechado Ganho". Ela se REPETE a cada funil (e unica por
# pipeline, nao global), o que torna o filtro por pipeline_id obrigatorio.
_WON_STAGE_KEY = "fechado_ganho"


def _move_deal_to_won(deal_id: str) -> bool:
    """Move o deal para "Fechado Ganho" — mesmo efeito do POST /api/sales.

    Registrar a venda e o que fecha o deal; sem isso o card fica parado no
    funil e o Kanban passa a mentir sobre o que ainda esta em aberto.

    O stage e procurado DENTRO do pipeline do proprio deal. Sem esse filtro a
    busca por `key` acharia o "Fechado Ganho" de QUALQUER funil e o card seria
    movido para um pipeline que nao e o dele — sumindo do quadro onde o
    vendedor o procura.
    """
    sb = get_supabase()
    deal = getattr(sb.table("deals").select("pipeline_id")
                   .eq("id", deal_id).maybe_single().execute(), "data", None) or {}
    pipeline_id = deal.get("pipeline_id")
    if not pipeline_id:
        return False

    stage = getattr(sb.table("pipeline_stages").select("id")
                    .eq("pipeline_id", pipeline_id)
                    .eq("key", _WON_STAGE_KEY)
                    .maybe_single().execute(), "data", None) or {}
    stage_id = stage.get("id")
    if not stage_id:
        return False

    agora = datetime.now(timezone.utc).isoformat()
    (sb.table("deals")
     .update({"stage_id": stage_id, "closed_at": agora, "updated_at": agora})
     .eq("id", deal_id).execute())
    return True


# Venda do webhook so cria card de Reposicao se for recente: o backfill historico e um
# order.created atrasado nao podem abrir cards em massa para vendas de meses atras.
JANELA_REPOSICAO_WEBHOOK = timedelta(days=7)


def venda_recente(sold_at_iso: str | None, agora: datetime | None = None) -> bool:
    """`sold_at` (ISO) esta dentro da janela de 7 dias? Data ilegivel → False (fail-closed)."""
    if not sold_at_iso:
        return False
    try:
        quando = datetime.fromisoformat(str(sold_at_iso).replace("Z", "+00:00"))
    except ValueError:
        return False
    if quando.tzinfo is None:
        quando = quando.replace(tzinfo=timezone.utc)
    agora = agora or datetime.now(timezone.utc)
    return quando >= agora - JANELA_REPOSICAO_WEBHOOK


def _deal_de_origem_do_lead(lead_id: str) -> str | None:
    """Deal mais recente do lead num funil que TEM reposicao mapeada (Atacado/Private Label).

    Venda do Bling entra sem deal (D7) e `ensure_reposicao_deal` e fail-closed sem deal:
    o destino da Reposicao depende do funil de ORIGEM. Sem nenhum deal mapeado → None, e
    nada e criado (criar no funil errado ja extraviou 19 cards em 09/2026).
    Ordena em Python para nao depender de `.order` (lead tem poucos deals).
    """
    from app.leads.reposicao import reposicao_pipeline_para
    res = (get_supabase().table("deals").select("id, pipeline_id, created_at")
           .eq("lead_id", lead_id).limit(200).execute())
    linhas = getattr(res, "data", None) or []
    linhas = sorted(linhas, key=lambda d: str(d.get("created_at") or ""), reverse=True)
    for deal in linhas:
        if reposicao_pipeline_para(deal.get("pipeline_id")):
            return deal.get("id")
    return None


def garantir_reposicao_apos_venda(lead_id: str | None, deal_id: str | None = None) -> None:
    """Chama `ensure_reposicao_deal` para a venda (spec P1.4). Nunca levanta.

    `deal_id` e o card que a venda fechou; sem ele, usa o deal de origem do lead. Falha
    aqui e logada e NAO desfaz a venda: o pedido ja existe no ERP.
    """
    if not lead_id:
        return
    try:
        from app.leads import reposicao
        origem = deal_id or _deal_de_origem_do_lead(lead_id)
        if not origem:
            logger.info("[BLING] venda do lead %s sem deal de funil mapeado — "
                        "Reposicao nao criada (fail-closed)", lead_id)
            return
        reposicao.ensure_reposicao_deal(lead_id, deal_id=origem)
    except Exception:
        logger.exception("[BLING] falha ao garantir a Reposicao do lead %s (venda mantida)",
                         lead_id)


async def _find_order_by_key(client, idempotency_key: str) -> dict | None:
    """Procura no Bling um pedido ja criado com este `numeroLoja`.

    Uma falha aqui NAO e silenciada de proposito: se a consulta nao respondeu,
    nao sabemos se o pedido existe, e postar no escuro e justamente o que
    duplica. Deixando a excecao subir, o job retenta com a MESMA chave e a
    consulta e refeita.
    """
    resp = await client.get("/pedidos/vendas",
                            params={"numerosLojas[]": [idempotency_key]})
    achados = resp.get("data") or []
    return achados[0] if achados else None


async def create_order(client, *, lead_id: str, deal_id: str | None, contact_id: int,
                       sold_at: str, sold_by: str | None, itens: list[dict],
                       payment: dict, seller_id: int | None,
                       discount: dict | None = None, notes: str = "",
                       idempotency_key: str | None = None,
                       conversation_id: str | None = None,
                       freight=0, freight_mode: int | None = None,
                       account: str = config.DEFAULT_ACCOUNT) -> dict:
    """Cria o pedido no Bling e projeta em `sales` + `sale_items`.

    `idempotency_key` vai para o campo `numeroLoja` (o "numero do pedido na loja
    de origem"), que o Bling guarda e permite filtrar via `numerosLojas[]`. Com
    ela, uma retentativa que ja tinha POSTado com sucesso reencontra o pedido em
    vez de criar o segundo. Quem gera a chave e o `enqueue` da fila, uma unica
    vez por job — ver o comentario la sobre o caminho sincrono.

    `account` identifica a conta Bling (CNPJ) da venda e e gravado em
    `bling_account` — a chave que agora distingue pedidos de contas diferentes
    que compartilham o mesmo `bling_order_id` (a numeracao e por conta). Tambem
    resolve loja/situacao via `config.account(account)`. NAO decide para qual
    conta a chamada HTTP vai: isso e do `client` recebido, que precisa ser o
    MESMO account — responsabilidade de quem chama.
    """
    # Retentativa: o pedido pode ja existir no ERP de uma tentativa anterior que
    # POSTou e caiu antes de gravar a `sales`.
    reaproveitado = None
    if idempotency_key:
        reaproveitado = await _find_order_by_key(client, idempotency_key)

    if reaproveitado:
        order_id = int(reaproveitado["id"])
        logger.warning("[BLING] pedido %s reaproveitado pela chave %s — nao POSTa "
                       "de novo (tentativa anterior criou e falhou depois)",
                       order_id, idempotency_key)
    else:
        conta = config.account(account)
        payload = build_order_payload(
            contact_id=contact_id, sold_at=sold_at, itens=itens, payment=payment,
            seller_id=seller_id, discount=discount, notes=notes,
            internal_notes=f"CRM lead {lead_id}" + (f" - deal {deal_id}" if deal_id else ""),
            store_id=conta.store_id, situacao_id=conta.situacao_id,
            freight=freight, freight_mode=freight_mode,
        )
        if idempotency_key:
            payload["numeroLoja"] = idempotency_key

        criado = await client.post("/pedidos/vendas", payload)
        order_id = int((criado.get("data") or {})["id"])

    # ---- daqui para baixo o pedido JA EXISTE no ERP ----
    # Gravar a linha com o bling_order_id vem antes de qualquer coisa que possa
    # falhar. Se uma excecao subisse daqui, o worker de fila retentaria
    # create_order e faria um SEGUNDO POST: pedido duplicado no Bling, estoque
    # baixado duas vezes. O bling_order_id na `sales` e a chave que amarra o
    # pedido ao CRM, entao ele e o primeiro a ser persistido.
    # MESMA funcao que montou as parcelas do payload. Calcular o total duas
    # vezes por caminhos diferentes e como `sales.value` divergiria do pedido no
    # ERP — foi exatamente assim que o frete se perdeu na primeira versao da
    # conversao de orcamento.
    total = order_net_total(itens, discount, freight)
    linha = {
        "lead_id": lead_id,
        "deal_id": deal_id,
        # Liga a venda ao atendimento que a gerou. Quem registra a venda a partir
        # do chat depende disso para a rastreabilidade — o POST /api/sales sempre
        # gravou este campo, e o modo Bling nao pode ser um degrau para tras.
        "conversation_id": conversation_id,
        # Meio-dia de Brasilia: o dia do pedido e o mesmo em BRT e em UTC.
        "sold_at": f"{sold_at}T12:00:00-03:00",
        "value": float(total),
        # Frete guardado a parte (alem de ja estar dentro de `value`) para a
        # edicao reabrir com ele: o PUT no Bling manda o pedido inteiro e, sem
        # este valor, salvar a edicao apagaria o frete do ERP.
        "freight": float(_money(_dec(freight))),
        "freight_mode": freight_mode,
        "product": product_summary(itens),
        "sold_by": sold_by,
        "origin": "crm",
        "status": "registrada",
        "bling_account": account,
        "bling_order_id": order_id,
        # `numero` e a situacao resolvida so existem apos o GET abaixo; sao
        # cosmeticos e o webhook order.updated os completa se o GET falhar.
        "bling_order_number": None,
        "bling_situacao_id": None,
        "payment_method_id": payment.get("method_id"),
        "payment_terms": "/".join(str(d) for d in (payment.get("terms") or [0])),
        "notes": notes or None,
    }
    sale_id = await asyncio.to_thread(_insert_sale, linha)

    # Itens e enriquecimento sao best-effort pelo mesmo motivo: uma falha aqui
    # nao pode virar retentativa, porque a retentativa duplica o pedido. Os dois
    # sao recuperaveis — `upsert_from_bling` reescreve itens e numero quando o
    # order.updated chegar.
    try:
        await asyncio.to_thread(_insert_items, sale_id, [
            {
                "bling_product_id": i["bling_product_id"],
                "codigo": i.get("codigo"),
                "descricao": i["descricao"],
                "quantidade": float(_dec(i["quantidade"])),
                "valor_unitario": float(_dec(i["valor_unitario"])),
                "desconto_percentual": float(_dec(i.get("desconto_percentual"))),
                "total": float(item_total(i)),
                "ordem": ordem,
            }
            for ordem, i in enumerate(itens)
        ])
    except Exception:
        logger.exception("[BLING] pedido %s criado, mas falhou ao gravar os itens",
                         order_id)

    numero = None
    try:
        # O POST devolve so o id. `numero` e a situacao resolvida vem no GET —
        # mas o pedido reaproveitado ja veio completo da consulta por chave,
        # entao nao gastamos outra requisicao do orcamento de 3 req/s.
        detalhe = reaproveitado or (
            await client.get(f"/pedidos/vendas/{order_id}")).get("data") or {}
        numero = detalhe.get("numero")
        situacao_id = (detalhe.get("situacao") or {}).get("id")
        await asyncio.to_thread(_update_sale, order_id, {
            "bling_order_number": numero,
            "bling_situacao_id": situacao_id,
            "bling_situacao_nome": await asyncio.to_thread(_situacao_nome, situacao_id, account),
        }, account)
    except Exception:
        logger.warning("[BLING] pedido %s criado, mas o GET de detalhe falhou; "
                       "numero e situacao ficam para o webhook", order_id,
                       exc_info=True)

    # Fecha o deal, como faz o POST /api/sales. Fica AQUI e nao no router para
    # que o caminho da fila (jobs.py retentando) tambem mova o card — senao a
    # venda que passou pelo 202 deixaria o deal parado no funil para sempre.
    # E4 (05/12/2026): pedido com kit degustacao nao fecha o card nem abre a Reposicao, igual a
    # venda que chega pelo Bling. O pedido e a venda ja estao gravados acima.
    from app.follow_up.kit import venda_e_kit
    tem_kit = venda_e_kit(itens)
    # S3a (K1): com kit, o card do lead vai para "Joao - Degustacao / Kit enviado"; sem kit, o
    # primeiro pedido de quem esta na Degustacao fecha aquele card e abre a Reposicao do segmento.
    from app.leads import degustacao
    funil_kit = await asyncio.to_thread(degustacao.apos_venda, sale_id)
    saiu_da_degustacao = funil_kit.get("acao") == "saiu"
    if tem_kit:
        logger.info("[BLING] pedido %s tem kit degustacao: card %s nao fecha; Degustacao = %s",
                    order_id, deal_id, funil_kit.get("acao"))

    movido = False
    if deal_id and not tem_kit and deal_id != funil_kit.get("deal_id"):
        try:
            movido = bool(await asyncio.to_thread(_move_deal_to_won, deal_id))
        except Exception:
            # Mesma regra do resto do bloco: depois do POST aceito nada levanta.
            # Um deal no stage errado e cosmetico e corrigivel na mao; propagar
            # o erro marcaria como falha uma venda que ja existe no ERP e faria
            # a fila retentar, duplicando o pedido.
            logger.exception("[BLING] pedido %s criado, mas falhou ao mover o "
                             "deal %s para Fechado Ganho", order_id, deal_id)

    # Reposicao (spec P1.4): o POST /api/sales cria o card via `sale_created`; este
    # caminho nao emite o evento, entao chama direto. Deal informado so conta se foi
    # MOVIDO para ganho; sem deal, vale o deal de origem do lead. Nunca levanta.
    if not tem_kit and not saiu_da_degustacao and (movido or not deal_id):
        await asyncio.to_thread(garantir_reposicao_apos_venda, lead_id,
                                deal_id if movido else None)

    logger.info("[BLING] pedido %s (numero %s) criado para o lead %s",
                order_id, numero, lead_id)
    return {
        "sale_id": sale_id,
        "bling_order_id": order_id,
        "bling_order_number": numero,
    }


def _situacao_nome(situacao_id: int | None, account: str) -> str | None:
    """Nome da situacao a partir do espelho. Ausencia devolve None, nunca levanta:
    situacao criada no painel e ainda nao sincronizada nao pode derrubar o
    processamento do webhook.

    Le SO de `bling_situacoes` (o espelho preenchido por `sync_situacoes`) —
    nunca chama a API do Bling aqui: essa funcao roda no meio do processamento
    do webhook e do POST de criacao, onde uma chamada extra so acrescentaria
    latencia e mais um jeito de falhar.

    Filtra por conta porque `bling_situacoes` tem PK composta (account, id): as
    situacoes padrao do Bling compartilham id entre contas, mas as personalizadas
    nao — sem o filtro, a venda de um CNPJ poderia exibir o rotulo da situacao
    homonima do outro.
    """
    if situacao_id is None:
        return None
    try:
        res = (get_supabase().table("bling_situacoes")
               .select("nome").eq("account", account)
               .eq("id", int(situacao_id)).limit(1).execute())
    except Exception:
        logger.warning("[BLING] lookup de situacao %s no espelho falhou",
                       situacao_id, exc_info=True)
        return None
    linhas = getattr(res, "data", None) or []
    return linhas[0].get("nome") if linhas else None


def _existing_sale(order_id: int, account: str) -> dict | None:
    # bling_order_id sozinho NAO identifica mais uma venda: e sequencia POR
    # CONTA, entao o pedido 10 pode existir (com lead/deal diferentes) nas
    # duas. Sem o filtro por conta, a conta 2 acharia a venda da conta 1.
    res = (get_supabase().table("sales")
           .select("id, origin, deal_id, lead_id, status, bling_situacao_id, "
                   "bling_situacao_nome, sold_by, payment_method_id, payment_terms, "
                   "devolucao_parcial")
           .eq("bling_order_id", order_id).eq("bling_account", account)
           .limit(1).execute())
    linhas = getattr(res, "data", None) or []
    return linhas[0] if linhas else None


def _sold_at_iso(pedido: dict, event_date: str | None) -> str | None:
    """Data da venda em timestamptz. Sem guarda, um pedido sem `data` viraria a
    string "NoneT12:00:00-03:00" e explodiria no Postgres no meio do webhook.

    Meio-dia de Brasilia (1e6381fe): as telas contam o dia em America/Sao_Paulo."""
    data = str(pedido.get("data") or "").strip()
    if data:
        return f"{data}T12:00:00-03:00"
    return event_date or None


def _upsert_sale(row: dict) -> str | None:
    # A linha ja chega com `bling_account` preenchido pelo chamador. O indice
    # unico agora e composto (migration 20260913_bling_multi_conta.sql: DROP do
    # sales_bling_order_id_key + CREATE de sales_bling_order_key em
    # (bling_account, bling_order_id)) porque o numero do pedido e uma
    # sequencia POR CONTA — sem a conta no on_conflict, o pedido 10 da conta 2
    # colidiria com o pedido 10 da conta 1 em vez de criar a propria linha.
    #
    # ATENCAO — armadilha ja paga uma vez nesta integracao (ver o comentario
    # longo na migration 20260818_bling_integracao.sql): os dubles do Supabase
    # usados nos testes deste modulo NAO validam que o par de colunas aqui
    # corresponde a um indice unico de verdade no Postgres. Um on_conflict que
    # nao bate com nenhum indice/constraint so falha contra o banco real, com
    # SQLSTATE 42P10 ("no unique or exclusion constraint matching the ON
    # CONFLICT specification") — teste verde aqui NAO prova que a migration foi
    # aplicada nem que o indice existe com este nome/colunas.
    res = (get_supabase().table("sales")
           .upsert(row, on_conflict="bling_account,bling_order_id").execute())
    return (getattr(res, "data", None) or [{}])[0].get("id")


def _replace_items(sale_id: str, itens: list[dict]) -> None:
    get_supabase().table("sale_items").delete().eq("sale_id", sale_id).execute()
    if itens:
        get_supabase().table("sale_items").insert(
            [{**i, "sale_id": sale_id} for i in itens]).execute()


# --------------------------------------------------------------------------
# Situacao -> status (B10 / G4 da avaliacao 2026-10-13, decisao D7)
# --------------------------------------------------------------------------
# Situacao padrao "Cancelado" do Bling. As situacoes PADRAO compartilham id entre
# contas (as personalizadas nao), entao este id vale como rede de seguranca
# quando o espelho `bling_situacoes` ainda nao tem a linha.
SITUACAO_CANCELADO_PADRAO = 12
# Trechos do nome (sem acento, minusculo) que tornam a situacao "cancelada" no
# CRM: Cancelado/Cancelada e as de devolucao TOTAL (Devolvido, Em devolucao, ...).
# Conferir os nomes reais de cada conta antes do deploy (runbook, secao 0).
_TRECHOS_CANCELAMENTO = ("cancelad", "devolv", "devoluc")
# Decisao do dono (revisao 2026-10-13): devolucao PARCIAL nao cancela a venda —
# parte do pedido ficou com o cliente. A venda continua contando e ganha a marca
# `sales.devolucao_parcial` + o alerta `bling_devolucao_parcial` para revisao.
_TRECHO_PARCIAL = "parcial"
# Decisao do dono (2026-10-13): "Em devolucao" (devolucao EM ANDAMENTO) tambem nao
# cancela — ainda pode nao se concretizar. Trata como a parcial: a venda segue
# contando e fica marcada para revisao. So "Cancelado" e devolucao TOTAL CONCLUIDA
# ("Devolvido", sem "parcial" e sem "em ") cancelam.
# OBS: a coluna `sales.devolucao_parcial` e o alerta `bling_devolucao_parcial`
# significam, na pratica, "devolucao a revisar" (parcial OU em andamento).
_TRECHO_EM_ANDAMENTO = "em devoluc"

# Classes de situacao (ver `classificar_situacao`).
CANCELA = "cancela"
DEVOLUCAO_PARCIAL = "devolucao_parcial"
NORMAL = "normal"
DESCONHECIDA = "desconhecida"


def _sem_acento(texto: str) -> str:
    import unicodedata
    return "".join(c for c in unicodedata.normalize("NFKD", texto)
                   if not unicodedata.combining(c)).lower()


def classificar_situacao(nome: str | None, situacao_id=None) -> str:
    """CANCELA, DEVOLUCAO_PARCIAL, NORMAL ou DESCONHECIDA.

    DESCONHECIDA = sem nome (lookup falhou ou situacao personalizada fora do
    espelho) e id diferente do Cancelado padrao. Com ela ninguem decide status
    nem apaga dado: nao da para saber se a venda foi cancelada ou nao.
    """
    if nome:
        normal = _sem_acento(str(nome))
        if any(t in normal for t in _TRECHOS_CANCELAMENTO):
            if "cancelad" not in normal and (
                    _TRECHO_PARCIAL in normal or _TRECHO_EM_ANDAMENTO in normal):
                return DEVOLUCAO_PARCIAL
            return CANCELA
        return NORMAL
    try:
        if situacao_id is not None and int(situacao_id) == SITUACAO_CANCELADO_PADRAO:
            return CANCELA
    except (TypeError, ValueError):
        pass
    return DESCONHECIDA


def situacao_cancela(nome: str | None, situacao_id=None) -> bool:
    """A situacao do Bling faz a venda contar como cancelada no CRM?"""
    return classificar_situacao(nome, situacao_id) == CANCELA


def _status_da_venda(existente: dict | None, pedido: dict, nome_situacao: str | None) -> str:
    """Status da venda depois deste pedido.

    - situacao de cancelamento/devolucao TOTAL -> 'cancelada';
    - devolucao PARCIAL continua venda (decisao do dono, ver `_TRECHO_PARCIAL`);
    - venda que estava cancelada POR CAUSA da situacao e saiu dela -> 'registrada'
      (reabertura no Bling);
    - venda cancelada por outro motivo (`order.deleted`, cancelamento no CRM)
      continua cancelada: um evento em situacao normal nao desfaz isso;
    - nome da situacao DESCONHECIDO (lookup falhou, situacao fora do espelho)
      nunca reabre: cancelada continua cancelada;
    - payload sem `situacao` nao decide nada: mantem o que havia.
    """
    atual = (existente or {}).get("status")
    if not pedido.get("situacao"):
        return "cancelada" if atual == "cancelada" else "registrada"
    classe = classificar_situacao(nome_situacao, (pedido.get("situacao") or {}).get("id"))
    if classe == CANCELA:
        return "cancelada"
    if atual == "cancelada":
        if classe == DESCONHECIDA:
            return "cancelada"
        estava_por_situacao = situacao_cancela(
            (existente or {}).get("bling_situacao_nome"),
            (existente or {}).get("bling_situacao_id"))
        return "registrada" if estava_por_situacao else "cancelada"
    return "registrada"


def _mesmo_id(a, b) -> bool:
    try:
        return a is not None and b is not None and int(a) == int(b)
    except (TypeError, ValueError):
        return False


def _avisar_devolucao_parcial(account: str, order_id: int, nome: str | None) -> None:
    """Alerta de revisao, com dedup POR PEDIDO. Nunca levanta (`alertar` e fail-soft)."""
    alertar("bling_devolucao_parcial", account,
            f"Devolucao parcial no Bling ({config.account(account).label})",
            f"Pedido {order_id} esta em '{nome}'. A venda continua contando no CRM; "
            "revisar o valor (sales.devolucao_parcial = true).",
            metadata={"pedido": order_id, "situacao": nome},
            chave=f"pedido:{order_id}", dedup_horas=24 * 30)


# --------------------------------------------------------------------------
# Frete, desconto e pagamento do pedido (G7)
# --------------------------------------------------------------------------
def _frete(pedido: dict) -> float | None:
    """`transporte.frete`, ou None quando o payload nao traz `transporte` (nao zera)."""
    if "transporte" not in pedido:
        return None
    return float(_money(_dec((pedido.get("transporte") or {}).get("frete"))))


def _desconto(pedido: dict) -> float | None:
    """Desconto de cabecalho em R$. PERCENTUAL e convertido sobre o total dos itens."""
    desconto = pedido.get("desconto")
    if not isinstance(desconto, dict):
        return None
    valor = _dec(desconto.get("valor"))
    if str(desconto.get("unidade") or "REAL").upper() == "PERCENTUAL":
        itens = _map_bling_items(pedido)
        if not itens:
            return None
        base = sum((_dec(i["total"]) for i in itens), Decimal("0"))
        return float(_money(base * valor / Decimal("100")))
    return float(_money(valor))


def _pagamento(pedido: dict) -> dict:
    """Forma de pagamento e prazos ("30/60") a partir das parcelas do pedido."""
    parcelas = [p for p in (pedido.get("parcelas") or []) if isinstance(p, dict)]
    if not parcelas:
        return {}
    saida: dict = {}
    forma = (parcelas[0].get("formaPagamento") or {}).get("id")
    if forma:
        saida["payment_method_id"] = int(forma)
    try:
        base = datetime.strptime(str(pedido.get("data")), "%Y-%m-%d").date()
        dias = [(datetime.strptime(str(p["dataVencimento"]), "%Y-%m-%d").date() - base).days
                for p in parcelas if p.get("dataVencimento")]
        if dias:
            saida["payment_terms"] = "/".join(str(max(d, 0)) for d in dias)
    except (KeyError, ValueError):
        pass
    return saida


# --------------------------------------------------------------------------
# Vendedor da venda: cascata D8 (B1)
# --------------------------------------------------------------------------
_cache_email_usuario: dict[str, str | None] = {}


def _email_do_mapa(account: str, seller_id) -> str | None:
    try:
        seller_id = int(seller_id or 0)
    except (TypeError, ValueError):
        return None
    if not seller_id:
        return None
    res = (get_supabase().table("bling_seller_map").select("user_email")
           .eq("account", account).eq("bling_seller_id", seller_id)
           .order("user_email").limit(1).execute())
    linhas = getattr(res, "data", None) or []
    email = (linhas[0] or {}).get("user_email") if linhas else None
    return email.strip().lower() if email else None


def _vendedor_do_contato(account: str, contact_id) -> int | None:
    if not contact_id:
        return None
    res = (get_supabase().table("bling_contacts").select("vendedor_id")
           .eq("account", account).eq("id", int(contact_id)).limit(1).execute())
    linhas = getattr(res, "data", None) or []
    return (linhas[0] or {}).get("vendedor_id") if linhas else None


def _email_do_usuario(user_id: str) -> str | None:
    """E-mail do usuario do CRM (auth.users) pelo uuid. Cache em processo; falha -> None."""
    if user_id in _cache_email_usuario:
        return _cache_email_usuario[user_id]
    try:
        resp = get_supabase().auth.admin.get_user_by_id(user_id)
        email = getattr(getattr(resp, "user", None), "email", None)
        email = email.strip().lower() if email else None
    except Exception:  # noqa: BLE001 — vendedor e enriquecimento, nunca derruba a venda
        logger.warning("[BLING] nao consegui ler o e-mail do usuario %s", user_id, exc_info=True)
        return None
    _cache_email_usuario[user_id] = email
    return email


def _responsavel_do_lead(lead_id: str | None) -> str | None:
    if not lead_id:
        return None
    res = (get_supabase().table("leads").select("assigned_to")
           .eq("id", lead_id).limit(1).execute())
    linhas = getattr(res, "data", None) or []
    uid = (linhas[0] or {}).get("assigned_to") if linhas else None
    return _email_do_usuario(str(uid)) if uid else None


def _venda_na_janela_do_lead(sold_at_iso: str | None, agora: datetime | None = None) -> bool:
    """`sold_at` cai nos ultimos `config.vendedor_lead_dias()` dias? Data
    ausente/ilegivel -> False (na duvida, nao atribui vendedor)."""
    if not sold_at_iso:
        return False
    try:
        quando = datetime.fromisoformat(str(sold_at_iso).replace("Z", "+00:00"))
    except ValueError:
        return False
    if quando.tzinfo is None:
        quando = quando.replace(tzinfo=timezone.utc)
    agora = agora or datetime.now(timezone.utc)
    return quando >= agora - timedelta(days=config.vendedor_lead_dias())


def _vendedor_da_venda(pedido: dict, lead_id: str | None, account: str,
                       sold_at: str | None = None) -> tuple[str | None, str | None]:
    """(sold_by, vendedor_fonte) pela regra D8, ou (None, None).

    1. `pedido.vendedor.id` -> `bling_seller_map` da conta  => 'bling_pedido'
    2. `bling_contacts.vendedor_id` do contato do pedido     => 'bling_contato'
    3. `leads.assigned_to` (uuid -> e-mail em auth.users)    => 'lead_assigned'
    Cada degrau falha sozinho (log) e cai para o proximo.

    Decisao do dono (revisao 2026-10-13): o 3o degrau e o responsavel ATUAL do
    lead, nao quem vendeu na epoca. So vale para venda com `sold_at` nos ultimos
    `BLING_VENDEDOR_LEAD_DIAS` dias (padrao 60). Venda mais antiga sem vendedor no
    pedido nem no contato fica SEM vendedor (`sold_by` e `vendedor_fonte` NULL —
    o "sem fonte" que ja existia). Vale para todos os caminhos (webhook,
    varredura, backfill e reconciliacao), porque todos passam por aqui.
    """
    contato_id = (pedido.get("contato") or {}).get("id")
    degraus = [
        ("bling_pedido",
         lambda: _email_do_mapa(account, (pedido.get("vendedor") or {}).get("id"))),
        ("bling_contato",
         lambda: _email_do_mapa(account, _vendedor_do_contato(account, contato_id))),
    ]
    if _venda_na_janela_do_lead(sold_at):
        degraus.append(("lead_assigned", lambda: _responsavel_do_lead(lead_id)))
    for fonte, resolver in degraus:
        try:
            email = resolver()
        except Exception:  # noqa: BLE001
            logger.warning("[BLING] vendedor: degrau %s falhou", fonte, exc_info=True)
            continue
        if email:
            return email, fonte
    return None, None


class PedidoSemLead(ValueError):
    """Venda nova sem lead: `sales.lead_id` e NOT NULL. Erro legivel no lugar do
    23502 do Postgres (que era o que enchia `bling_webhook_events.last_error`)."""


async def upsert_from_bling(pedido: dict, *, lead_id: str | None,
                            event_date: str | None,
                            account: str = config.DEFAULT_ACCOUNT) -> str | None:
    """Projeta um pedido do Bling em `sales` (webhook, backfill, varredura).

    O UNIQUE composto em (bling_account, bling_order_id) faz o pedido que o CRM
    acabou de criar casar com a linha ja gravada — nao duplica quando o webhook
    volta. E composto, e nao so `bling_order_id`, porque o numero do pedido e
    uma sequencia POR CONTA: o pedido 10 pode existir, com clientes diferentes,
    nas duas contas Bling ao mesmo tempo.

    Fase 1 (avaliacao 2026-10-13): tambem grava a situacao como status
    (cancelado/devolucao -> 'cancelada', com reversao), o frete, o desconto, a
    forma de pagamento e o vendedor (D8). So entra no upsert o que o pedido
    TRAZ: chave ausente no payload nao zera coluna nenhuma.
    """
    order_id = int(pedido["id"])
    existente = await asyncio.to_thread(_existing_sale, order_id, account)

    # Payload de webhook costuma vir RESUMIDO, sem `itens`. Nesse caso nao
    # tocamos em sale_items nem em `product`: um order.updated magro apagaria os
    # itens que o CRM acabou de gravar completos e reescreveria o resumo do
    # produto para "Pedido Bling".
    traz_itens = bool(pedido.get("itens"))

    lead_final = (existente or {}).get("lead_id") or lead_id
    if not lead_final and not existente:
        raise PedidoSemLead(
            f"pedido {order_id} (conta {account}) sem lead: contato "
            f"{(pedido.get('contato') or {}).get('id')} nao resolvido")

    situacao_id = (pedido.get("situacao") or {}).get("id")
    situacao_nome = await asyncio.to_thread(_situacao_nome, situacao_id, account)
    if situacao_nome is None and _mesmo_id(situacao_id, (existente or {}).get("bling_situacao_id")):
        # Lookup falhou (transitorio) ou a situacao saiu do espelho, mas o pedido
        # continua na MESMA situacao: o nome ja gravado continua valendo.
        situacao_nome = (existente or {}).get("bling_situacao_nome")

    linha = {
        "bling_account": account,
        "bling_order_id": order_id,
        "lead_id": lead_final,
        # Venda vinda do ERP entra sem deal (D7); venda do CRM mantem o dela.
        "deal_id": (existente or {}).get("deal_id"),
        "value": float(_dec(pedido.get("total"))),
        # A origem e imutavel depois de definida: o webhook de volta nao pode
        # reescrever 'crm' para 'bling'.
        "origin": (existente or {}).get("origin") or "bling",
        "status": _status_da_venda(existente, pedido, situacao_nome),
        "bling_order_number": pedido.get("numero"),
        "bling_situacao_id": situacao_id,
        "bling_event_date": event_date,
    }
    # Nome desconhecido nunca apaga um nome ja gravado (nem decide status, ver
    # `_status_da_venda`). Venda nova sem nome segue gravando NULL, como antes.
    if situacao_nome is not None or not (existente or {}).get("bling_situacao_nome"):
        linha["bling_situacao_nome"] = situacao_nome

    # Devolucao parcial (decisao do dono): continua venda, marcada para revisao.
    # So decide com a situacao conhecida; ausente/desconhecida nao mexe na marca.
    classe = (classificar_situacao(situacao_nome, situacao_id)
              if pedido.get("situacao") else DESCONHECIDA)
    if classe != DESCONHECIDA:
        linha["devolucao_parcial"] = classe == DEVOLUCAO_PARCIAL
        if classe == DEVOLUCAO_PARCIAL and not (existente or {}).get("devolucao_parcial"):
            _avisar_devolucao_parcial(account, order_id, situacao_nome)

    sold_at = _sold_at_iso(pedido, event_date)
    if sold_at:
        linha["sold_at"] = sold_at

    frete = _frete(pedido)
    if frete is not None:
        linha["freight"] = frete
    desconto = _desconto(pedido)
    if desconto is not None:
        linha["discount"] = desconto

    # Pagamento: o Bling e a fonte para a venda importada; na venda do CRM so
    # completa o que estiver vazio (o CRM ja gravou o que o vendedor escolheu).
    origem = linha["origin"]
    for coluna, valor in _pagamento(pedido).items():
        if not existente or origem == "bling" or existente.get(coluna) in (None, ""):
            linha[coluna] = valor

    # Vendedor (D8): nunca em venda do CRM/manual, nunca por cima de `sold_by`.
    if origem == "bling" and not (existente or {}).get("sold_by"):
        email, fonte = await asyncio.to_thread(_vendedor_da_venda, pedido, lead_final,
                                               account, linha.get("sold_at"))
        if email:
            linha["sold_by"] = email
            linha["vendedor_fonte"] = fonte

    if traz_itens:
        linha["product"] = product_summary(_map_bling_items(pedido))
    elif not existente:
        # Venda nova sem itens no payload: `product` e NOT NULL e precisa de algo.
        linha["product"] = "Pedido Bling"

    sale_id = await asyncio.to_thread(_upsert_sale, linha)
    if sale_id and traz_itens:
        await asyncio.to_thread(_replace_items, sale_id, _map_bling_items(pedido))
    return sale_id


def _update_sale(order_id: int, payload: dict, account: str) -> None:
    # bling_order_id sozinho casaria com o pedido de MESMO numero em outra
    # conta (a numeracao e por conta) — .eq("bling_account", ...) e o que evita
    # que um update destinado ao pedido 10 da conta 2 alcance o pedido 10 da
    # conta 1.
    (get_supabase().table("sales").update(payload)
     .eq("bling_order_id", order_id).eq("bling_account", account).execute())


async def cancel_from_bling(order_id: int, *, event_date: str | None,
                            account: str = config.DEFAULT_ACCOUNT) -> None:
    """`order.deleted`: marca cancelada, preserva linha e itens.

    Filtra por `bling_account` alem de `bling_order_id` (via `_update_sale`):
    o numero do pedido se REPETE entre contas Bling, entao sem esse filtro
    cancelar o pedido 10 da conta 2 cancelaria, em silencio, o pedido 10 da
    conta 1.
    """
    await asyncio.to_thread(_update_sale, int(order_id), {
        "status": "cancelada", "bling_event_date": event_date,
    }, account)
