"""O que o lead respondeu nos botões: memória, resumo para o vendedor e os três estados.

Puro (sem banco, sem rede). Três usos, todos da investigação do CRM de 30/11/2026:

  • decisão 20: o repasse leva ao João o resumo do que o lead respondeu e digitou. Até
    aqui a nota dizia "Nenhuma qualificação por conversa — abordar direto" e o João
    recomeçava do zero (F4);
  • decisão 22: REPASSADO, QUALIFICADO e "PEDIU HUMANO" são coisas diferentes. Hoje
    todo repasse vira "qualificado" (F2, achado 9);
  • a memória que os dois precisam: `flow_state.respostas`, uma linha por clique.

Regra de QUALIFICADO (decisão 22), lida das respostas:
  declarou o tipo de negócio, viu preço e mínimo e disse que serve (o que carrega a
  intenção de pedir o mínimo de R$ 500), deu prazo com data e tem CNPJ ou MEI quando
  vai revender. Brinde não exige CNPJ (decisão 9). No private label: disse a situação
  da marca, o lote, deu prazo com data e aceitou a oferta.

Brinde (A2, R4, E23 — 05/12/2026): nos dados é private label; aqui ele é reconhecido
pelas telas B0/B1 e sai MARCADO (`e_brinde`, chave `brinde` dos estados, "BRINDE" no
resumo). Sem logo qualifica com prazo com data; com a logo do cliente, pela regra do
private label (lote e prazo com data).
"""
from __future__ import annotations

CHAVE = "respostas"
MAX_RESPOSTAS = 40
MAX_DIGITADOS = 5
MAX_CHARS_DIGITADO = 200

# Nó → rótulo curto que o vendedor lê.
_ROTULO_DO_NO = {
    "N0": "Caso", "N1": "Negócio", "NP": "Preço e mínimo", "N2": "Volume", "NC": "CNPJ",
    "N3": "Fornecedor", "N4": "Prazo", "N5": "Oferta", "N5b": "Oferta (Suave)",
    "P1": "Marca", "P2": "Lote", "P3": "Lançamento", "P4": "Oferta", "P4b": "Oferta (silk)",
    "B0": "Brinde: embalagem", "B0b": "Brinde: embalagem",
    "B1": "Brinde: unidades", "B2": "Brinde: prazo", "B3": "Oferta",
    "C1": "Consumo", "E1": "Destino", "E2": "Exportação", "E3": "Objetivo", "E4": "Oferta",
}
_RAMO_HUMANO = {"atacado": "atacado", "private_label": "marca própria",
                "consumo": "consumo", "exportacao": "exportação"}

_PRAZO_COM_DATA = {"dias15", "mes", "dias30", "meses23"}
_ACEITOU_OFERTA = {("NP", "serve"), ("N5", "sim"), ("N5b", "sim"), ("B3", "sim"),
                   ("P4", "sim"), ("P4b", "sim")}
# Marca gravada nas respostas quando o lead DIGITOU pedindo gente e foi levado antes à
# tela de preço (Rodada 2, N38).
ID_PEDIU_HUMANO = "pediu_humano"
_PEDE_HUMANO = {"pessoa", "duvida", "falar_joao", ID_PEDIU_HUMANO}
_MOTIVOS_PEDIU_HUMANO = {"pediu_vendedor", "ruido"}


def respostas_do(estado) -> list[dict]:
    """As respostas gravadas, tolerando `flow_state` corrompido."""
    if not isinstance(estado, dict):
        return []
    bruto = estado.get(CHAVE)
    if not isinstance(bruto, list):
        return []
    return [r for r in bruto if isinstance(r, dict) and r.get("no") and r.get("id")]


def com_resposta(estado, no: str | None, botao_id: str | None, rotulo: str | None) -> list[dict]:
    """Lista de respostas com o clique deste turno. Clique repetido no mesmo nó substitui."""
    atuais = respostas_do(estado)
    if not no or not botao_id:
        return atuais
    novas = [r for r in atuais if r.get("no") != no]
    novas.append({"no": no, "id": str(botao_id), "rotulo": (rotulo or str(botao_id))[:60]})
    return novas[-MAX_RESPOSTAS:]


def _mapa(respostas: list[dict]) -> dict[str, str]:
    return {r["no"]: r["id"] for r in respostas}


def e_brinde(respostas: list[dict]) -> bool:
    """O lead entrou pelo caminho de brinde (com ou sem a logo dele)."""
    m = _mapa(respostas)
    return "B0" in m or "B1" in m


def _brinde_com_logo(m: dict[str, str]) -> bool:
    """Última escolha de embalagem: a da B0b ("ainda não sei") vence a da B0."""
    return (m.get("B0b") or m.get("B0")) == "com_logo"


def qualifica(respostas: list[dict]) -> bool:
    """Regra da decisão 22. Só o que o lead DECLAROU nos botões conta."""
    m = _mapa(respostas)
    aceitou = any((no, bid) in _ACEITOU_OFERTA for no, bid in m.items())
    if not aceitou:
        return False
    if "B0" in m or "B1" in m:                      # brinde: sem CNPJ
        if _brinde_com_logo(m):                     # com logo: regra do private label
            return "P2" in m and m.get("P3") in _PRAZO_COM_DATA
        return m.get("B2") in _PRAZO_COM_DATA
    if "P1" in m and "N1" not in m:                 # marca própria
        return "P2" in m and m.get("P3") in _PRAZO_COM_DATA
    return ("N1" in m and m.get("NC") in ("cnpj", "mei")
            and m.get("N4") in _PRAZO_COM_DATA)


def pediu_humano(respostas: list[dict], motivo_codigo: str | None) -> bool:
    """Pediu gente em algum momento (botão ou texto), e não só chegou ao fim do fluxo.

    Vale para quem pediu e passou antes pela tela de preço (Rodada 2, N38): a marca
    `ID_PEDIU_HUMANO` fica nas respostas quando o texto "atendente" o levou até lá.
    """
    if motivo_codigo in _MOTIVOS_PEDIU_HUMANO:
        return True
    return any(r.get("id") in _PEDE_HUMANO for r in respostas)


def criterios(respostas: list[dict]) -> dict | None:
    """Os critérios da decisão 22 que o lead cumpriu, ou None se a regra não fechou.

    Forma combinada com a F6 (`leads.metadata.qualificacao.criterios`). `cnpj_ou_mei`
    só existe no atacado: brinde passa com CPF (decisão 9) e o private label não
    pergunta CNPJ (Rodada 2, N23); nos dois a chave fica None.
    """
    if not qualifica(respostas):
        return None
    m = _mapa(respostas)
    rotulo = {r["no"]: (r.get("rotulo") or r["id"]) for r in respostas}
    if "B0" in m or "B1" in m:
        if _brinde_com_logo(m):
            tipo, prazo, cnpj = "brinde com a logo do cliente", rotulo.get("P3"), None
        else:
            tipo, prazo, cnpj = "brinde na embalagem Canastra", rotulo.get("B2"), None
    elif "P1" in m and "N1" not in m:
        tipo, prazo, cnpj = f"marca própria: {rotulo.get('P1')}", rotulo.get("P3"), None
    else:
        tipo, prazo, cnpj = rotulo.get("N1"), rotulo.get("N4"), True
    return {"tipo_negocio": tipo, "pedido_500": True, "preco_ok": True,
            "prazo": prazo, "cnpj_ou_mei": cnpj}


def estados(respostas: list[dict], motivo_codigo: str | None) -> dict:
    """`{"qualificado", "pediu_humano"}` para o evento `repasse`; com `criterios`
    quando a regra fechou (vira o carimbo `metadata.qualificacao`)."""
    saida = {"qualificado": qualifica(respostas),
             "pediu_humano": pediu_humano(respostas, motivo_codigo)}
    detalhe = criterios(respostas)
    if detalhe:
        saida["criterios"] = detalhe
    if e_brinde(respostas):
        saida["brinde"] = True
    return saida


def resumo(respostas: list[dict], digitados: list[str] | None = None,
           ramo: str | None = None, motivo_codigo: str | None = None) -> str:
    """Texto curto para a nota de transbordo. Vazio quando não há nada a dizer."""
    partes: list[str] = []
    if ramo in _RAMO_HUMANO:
        partes.append(f"Ramo: {_RAMO_HUMANO[ramo]}")
    if e_brinde(respostas):
        m = _mapa(respostas)
        if _brinde_com_logo(m):
            jeito = "com a logo do cliente"
        elif "B1" in m or m.get("B0") == "canastra":
            jeito = "na embalagem Canastra"
        else:
            jeito = "embalagem a definir"
        partes.append(f"BRINDE ({jeito}; pode ser no CPF)")
    for r in respostas:
        if r["no"] == "N0":
            continue
        partes.append(f"{_ROTULO_DO_NO.get(r['no'], r['no'])}: {r.get('rotulo') or r['id']}")
    linhas: list[str] = []
    if partes:
        linhas.append("📋 Respondeu nos botões — " + " · ".join(partes) + ".")
    textos = [t.strip().replace("\n", " ")[:MAX_CHARS_DIGITADO]
              for t in (digitados or []) if isinstance(t, str) and t.strip()]
    if textos:
        linhas.append("✍️ Digitou — " + " | ".join(f"“{t}”" for t in textos[-MAX_DIGITADOS:]))
    if not linhas:
        return ""
    est = estados(respostas, motivo_codigo)
    marca = "QUALIFICADO pela regra" if est["qualificado"] else "repassado sem qualificar"
    if est["pediu_humano"]:
        marca += ", PEDIU HUMANO"
    linhas.append(f"Estado: {marca}.")
    return " ".join(linhas)
