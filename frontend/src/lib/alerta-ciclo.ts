/**
 * Regras puras do alerta de ciclo (decisões 34, 35, N21, N44, A4 e H50 do Rafael).
 *
 * Para cada cliente recorrente, de private label e unidade da Praça da Moça, o CRM calcula o
 * ciclo normal de recompra e, quando o cliente passa dele, avisa o JOÃO. Nenhuma mensagem vai ao
 * cliente. O banco devolve os fatos (função `alerta_de_ciclo_fatos`); aqui se decide o grupo, o
 * ciclo, o estado e a ordem. Nada de rede nem de tela neste arquivo.
 *
 * "Pedido" quer dizer o mesmo que na régua automática do backend
 * (`follow_up/service.py`, `_pedidos` e `classificar_cliente_de_reposicao`): venda não cancelada
 * e sem item de kit de degustação. Quem a régua cobre (atacado com 1 ou 2 pedidos) nunca entra
 * aqui, e quem entra aqui a régua tem de pular: um cliente, um caminho.
 *
 * Estados:
 *   no_ciclo   ainda dentro do ciclo (mais a folga)
 *   aberto     passou do ciclo: o João precisa agir
 *   contatado  o João falou com ele depois do vencimento; volta se passar um ciclo (14–30 dias)
 *   adiado     o João adiou até uma data
 *   perdido    o João marcou como perdido depois do último pedido (até comprar de novo)
 *   parado     além de 3 ciclos ou 180 dias: sai do alerta (é base parada / pesquisa de perda)
 */

export type GrupoCiclo = "praca_da_moca" | "recorrente" | "private_label";
export type EstadoCiclo = "no_ciclo" | "aberto" | "contatado" | "adiado" | "perdido" | "parado";

export const ESTADOS: readonly EstadoCiclo[] = ["aberto", "contatado", "adiado", "perdido", "no_ciclo", "parado"];

export const ROTULO_GRUPO: Record<GrupoCiclo, string> = {
  praca_da_moca: "Praça da Moça",
  recorrente: "Recorrente",
  private_label: "Private label",
};

/** A régua automática cobre até isto de pedidos no atacado (backend: REPOSICAO_MAX_PEDIDOS_NA_REGUA). */
export const MAX_PEDIDOS_NA_REGUA = 2;
/** Ciclo do segmento, para quem não tem 3 dias de pedido (mediana medida pela F7, 30/11/2026). */
export const CICLO_PADRAO = { private_label: 36, atacado: 42 } as const;
/** Ciclo nunca menor que isto: pedidos colados não viram alerta toda semana. */
export const CICLO_MINIMO_DIAS = 14;
/** Folga depois do ciclo: o maior entre 7 dias e 20% do ciclo. */
export const FOLGA_MINIMA_DIAS = 7;
export const FOLGA_FRACAO = 0.2;
/** Depois de 3 ciclos (ou 180 dias, o que vier antes) o cliente sai do alerta: está parado. */
export const JANELA_CICLOS = 3;
export const JANELA_MAXIMA_DIAS = 180;
/** Contato do João silencia o alerta por um ciclo, entre estes limites. */
export const SILENCIO_MINIMO_DIAS = 14;
export const SILENCIO_MAXIMO_DIAS = 30;
/** O João vê no máximo isto de abertos de uma vez; o resto espera, contado. */
export const TETO_ABERTOS = 10;

const DIA = 86_400_000;

/** Uma linha da função `alerta_de_ciclo_fatos` do banco: os fatos de um cliente candidato. */
export interface LinhaCiclo {
  lead_id: string;
  nome: string | null;
  empresa: string | null;
  telefone: string | null;
  segmento: string | null;
  /** Tem pedido com produto "Praça da Moça". */
  eh_pdm: boolean;
  /** Pediu para parar no WhatsApp: só telefone. */
  opt_out: boolean;
  /** Vendas que são pedido (não canceladas, sem kit). Conta como a régua conta. */
  n_pedidos: number;
  /** Dias (Brasília, 'AAAA-MM-DD') em que houve pedido, sem repetição. */
  dias_pedido: string[];
  valor_12m: number | null;
  /** Card aberto em "João - Reposição …", se houver. */
  card_id: string | null;
  card_funil: "atacado" | "private_label" | null;
  /** Último contato do João: mensagem dele, orçamento dele ou "falei com ele" no alerta. */
  ultimo_contato_em: string | null;
  /** Último "adiar até" do alerta ('AAAA-MM-DD'). */
  adiar_ate: string | null;
  /** Último "cliente perdido" do alerta. */
  perdido_em: string | null;
}

export interface ItemCiclo {
  lead_id: string;
  grupo: GrupoCiclo;
  estado: EstadoCiclo;
  nome: string | null;
  empresa: string | null;
  telefone: string | null;
  segmento: string | null;
  card_id: string | null;
  so_telefone: boolean;
  n_pedidos: number;
  ultimo_pedido: string;
  ciclo_dias: number;
  ciclo_proprio: boolean;
  dias_sem_pedido: number;
  /** Dias além do ciclo (negativo = ainda falta). */
  dias_de_atraso: number;
  /** Dia em que o alerta abre (último pedido + ciclo + folga + 1). */
  avisa_em: string;
  /** Contatado ou adiado: dia em que o alerta volta, se não houver pedido. */
  volta_em: string | null;
  valor_12m: number;
}

export interface AlertasMontados {
  /** Os abertos que o João vê agora, na ordem de atender (no máximo TETO_ABERTOS). */
  abertos: ItemCiclo[];
  /** Abertos além do teto, que entram conforme os de cima saem. */
  na_espera: number;
  contagem: Record<EstadoCiclo, number>;
  /** Clientes no alerta (todos os estados). */
  total: number;
  /** Todos os itens, para a visão do Rafael. */
  itens: ItemCiclo[];
}

// ── Datas ──────────────────────────────────────────────────────────────────

const FORMATO_SP = new Intl.DateTimeFormat("en-CA", {
  timeZone: "America/Sao_Paulo", year: "numeric", month: "2-digit", day: "2-digit",
});

/** O dia de hoje em Brasília, 'AAAA-MM-DD'. */
export function hojeEmSaoPaulo(agora: Date): string {
  return FORMATO_SP.format(agora);
}

function diaParaMs(dia: string): number {
  return Date.UTC(Number(dia.slice(0, 4)), Number(dia.slice(5, 7)) - 1, Number(dia.slice(8, 10)));
}

/** Dias corridos de `de` até `ate` (datas 'AAAA-MM-DD'). */
export function diasEntreDatas(de: string, ate: string): number {
  return Math.round((diaParaMs(ate) - diaParaMs(de)) / DIA);
}

function somarDias(dia: string, n: number): string {
  return new Date(diaParaMs(dia) + n * DIA).toISOString().slice(0, 10);
}

/** Dia (Brasília) de um instante ISO; null se não der para ler. */
function diaDoInstante(iso: string | null): string | null {
  if (!iso) return null;
  const t = new Date(iso);
  return Number.isNaN(t.getTime()) ? null : hojeEmSaoPaulo(t);
}

// ── Quem é do alerta ───────────────────────────────────────────────────────

function ehPrivateLabel(l: LinhaCiclo): boolean {
  return l.eh_pdm || l.segmento === "private_label" || l.card_funil === "private_label";
}

/** O grupo do cliente no alerta, ou null quando ele é da régua automática (ou não tem pedido). */
export function grupoDoCliente(l: LinhaCiclo): GrupoCiclo | null {
  if (!l.n_pedidos || l.n_pedidos <= 0 || !l.dias_pedido?.length) return null;
  if (l.eh_pdm) return "praca_da_moca";
  if (l.n_pedidos > MAX_PEDIDOS_NA_REGUA) return "recorrente";
  if (ehPrivateLabel(l)) return "private_label";
  return null;
}

// ── Ciclo ──────────────────────────────────────────────────────────────────

function mediana(valores: number[]): number {
  const v = [...valores].sort((a, b) => a - b);
  const meio = Math.floor(v.length / 2);
  return v.length % 2 ? v[meio] : (v[meio - 1] + v[meio]) / 2;
}

/**
 * O ciclo de recompra do cliente. Com 3 ou mais dias de pedido: a mediana dos intervalos entre
 * eles (ciclo próprio). Sem isso: o do segmento (private label e Praça da Moça 36, atacado 42).
 * Nunca abaixo de CICLO_MINIMO_DIAS.
 */
export function cicloDoCliente(l: LinhaCiclo): { dias: number; proprio: boolean } {
  const dias = [...new Set(l.dias_pedido ?? [])].sort();
  if (dias.length >= 3) {
    const intervalos = dias.slice(1).map((d, i) => diasEntreDatas(dias[i], d));
    return { dias: Math.max(CICLO_MINIMO_DIAS, Math.round(mediana(intervalos))), proprio: true };
  }
  const padrao = ehPrivateLabel(l) ? CICLO_PADRAO.private_label : CICLO_PADRAO.atacado;
  return { dias: Math.max(CICLO_MINIMO_DIAS, padrao), proprio: false };
}

export function folgaDoCiclo(ciclo: number): number {
  return Math.max(FOLGA_MINIMA_DIAS, Math.round(ciclo * FOLGA_FRACAO));
}

function silencioDoContato(ciclo: number): number {
  return Math.min(SILENCIO_MAXIMO_DIAS, Math.max(SILENCIO_MINIMO_DIAS, ciclo));
}

// ── Estado ─────────────────────────────────────────────────────────────────

/** O estado de um cliente hoje. null = não é do alerta (régua automática ou sem pedido). */
export function avaliarCliente(l: LinhaCiclo, hoje: string): ItemCiclo | null {
  const grupo = grupoDoCliente(l);
  if (!grupo) return null;
  const { dias: ciclo, proprio } = cicloDoCliente(l);
  const ultimo = [...l.dias_pedido].sort().at(-1)!;
  const diasSem = diasEntreDatas(ultimo, hoje);
  const limite = ciclo + folgaDoCiclo(ciclo);
  const janela = Math.min(JANELA_CICLOS * ciclo, JANELA_MAXIMA_DIAS);
  const vence = somarDias(ultimo, ciclo);

  const contato = diaDoInstante(l.ultimo_contato_em);
  const perdido = diaDoInstante(l.perdido_em);
  const voltaDoContato = contato && contato >= vence ? somarDias(contato, silencioDoContato(ciclo)) : null;

  let estado: EstadoCiclo;
  let voltaEm: string | null = null;
  if (diasSem <= limite) estado = "no_ciclo";
  else if (diasSem > janela) estado = "parado";
  else if (perdido && perdido >= ultimo) estado = "perdido";
  else if (l.adiar_ate && l.adiar_ate > hoje) { estado = "adiado"; voltaEm = l.adiar_ate; }
  else if (voltaDoContato && voltaDoContato > hoje) { estado = "contatado"; voltaEm = voltaDoContato; }
  else estado = "aberto";

  return {
    lead_id: l.lead_id,
    grupo,
    estado,
    nome: l.nome,
    empresa: l.empresa,
    telefone: l.telefone,
    segmento: l.segmento,
    card_id: l.card_id,
    so_telefone: Boolean(l.opt_out),
    n_pedidos: l.n_pedidos,
    ultimo_pedido: ultimo,
    ciclo_dias: ciclo,
    ciclo_proprio: proprio,
    dias_sem_pedido: diasSem,
    dias_de_atraso: diasSem - ciclo,
    avisa_em: somarDias(ultimo, limite + 1),
    volta_em: voltaEm,
    valor_12m: Number(l.valor_12m) || 0,
  };
}

/** Ordem de atender: maior valor em 12 meses primeiro; empate, o mais atrasado. */
function ordemDeAtender(a: ItemCiclo, b: ItemCiclo): number {
  return b.valor_12m - a.valor_12m || b.dias_de_atraso - a.dias_de_atraso || a.lead_id.localeCompare(b.lead_id);
}

export function montarAlertas(linhas: LinhaCiclo[], agora: Date): AlertasMontados {
  const hoje = hojeEmSaoPaulo(agora);
  const porLead = new Map<string, ItemCiclo>();
  for (const l of linhas) {
    if (porLead.has(l.lead_id)) continue;
    const item = avaliarCliente(l, hoje);
    if (item) porLead.set(l.lead_id, item);
  }
  const itens = [...porLead.values()].sort(ordemDeAtender);
  const contagem = Object.fromEntries(ESTADOS.map((e) => [e, 0])) as Record<EstadoCiclo, number>;
  for (const i of itens) contagem[i.estado] += 1;
  const todosAbertos = itens.filter((i) => i.estado === "aberto");
  return {
    abertos: todosAbertos.slice(0, TETO_ABERTOS),
    na_espera: Math.max(0, todosAbertos.length - TETO_ABERTOS),
    contagem,
    total: itens.length,
    itens,
  };
}
