/**
 * Regras puras da fila do dia do vendedor (decisões 28, 30, N17, N52, N53, J2, H2 e H13).
 *
 * A fila é uma lista só, na ordem em que o vendedor deve atender. O banco devolve os fatos de
 * cada lead candidato (função `fila_do_dia`); aqui se decide o grupo, a ordem, a ação e o prazo.
 * Nada de rede nem de tela neste arquivo.
 *
 * Grupos, na ordem da fila:
 *   1. cliente_esperando  cliente escreveu por último no número do vendedor
 *   2. retorno            o dia que o vendedor marcou ("Adiar", "Liguei") chegou (fatia 2)
 *   3. repasse_novo       repassado há até 96 h, sem resposta humana
 *   4. repasse_atrasado   idem, de 4 a 14 dias
 *   5. preso              ficou preso nos botões e foi trazido ao quadro sem contato
 *   6. proposta           orçamento de 3+ dias sem venda; janela fechada = ligar (N52)
 *
 * Depois que o vendedor age (fatia 2): adiado some até a data e volta como "retorno";
 * encerrado some; se o cliente escreve depois da ação, o item volta na hora.
 */
import { dentroDaJanela, type Janela } from "@/lib/repasse-popup";

export type Grupo = "cliente_esperando" | "retorno" | "repasse_novo" | "repasse_atrasado" | "preso" | "proposta";
export type TipoAcao = "adiado" | "nao_atendeu" | "encerrado";
export type Acao = "responder" | "abrir_conversa" | "ligar";

export const GRUPOS: readonly Grupo[] = [
  "cliente_esperando", "retorno", "repasse_novo", "repasse_atrasado", "preso", "proposta",
];

export const ROTULO_GRUPO: Record<Grupo, string> = {
  cliente_esperando: "Cliente esperando",
  retorno: "Retorno marcado",
  repasse_novo: "Repasse novo",
  repasse_atrasado: "Repasse atrasado",
  preso: "Preso nos botões",
  proposta: "Proposta aberta",
};

/** Repasse mais novo que isto é "novo": a mesma janela do aviso de repasse (pop-up). */
export const REPASSE_NOVO_HORAS = 96;
/** Janela de atendimento do WhatsApp: texto livre até 24 h depois da última mensagem do cliente. */
export const JANELA_WHATSAPP_HORAS = 24;
/** 1ª resposta: 15 min no horário; fora dele, 30 min depois da abertura seguinte (N49). */
export const PRAZO_NO_HORARIO_MIN = 15;
export const PRAZO_APOS_ABERTURA_MIN = 30;

const HORA = 3_600_000;
const MINUTO = 60_000;

/** Uma linha da função `fila_do_dia` do banco: os fatos de um lead candidato. */
export interface LinhaFila {
  vendedor_id: string;
  lead_id: string;
  nome: string | null;
  empresa: string | null;
  telefone: string | null;
  segmento: string | null;
  /** Conversa do lead no número do vendedor, se existir. */
  conversa_id: string | null;
  /** A última mensagem dessa conversa é do cliente e ninguém clicou em "Finalizar" depois. */
  cliente_por_ultimo: boolean;
  ultima_do_cliente_em: string | null;
  ultima_do_cliente: string | null;
  /** Último repasse ao vendedor ainda sem resposta humana (até 14 dias). */
  repasse_em: string | null;
  repasse_motivo: string | null;
  repasse_preso: boolean;
  /** Orçamento mais recente, com 3+ dias e sem venda depois. */
  orcamento_em: string | null;
  orcamento_valor: number | null;
  orcamento_numero: number | null;
  /** Última ação do vendedor neste item (fatia 2). Ausente na função de 07/12. */
  acao_tipo?: TipoAcao | null;
  acao_em?: string | null;
  /** Quando o item volta (adiado, não atendeu). */
  acao_retornar_em?: string | null;
  /** Última mensagem do vendedor ao lead, em qualquer conversa: diz se o retorno foi cumprido. */
  ultima_do_vendedor_em?: string | null;
}

export interface ItemFila {
  lead_id: string;
  vendedor_id: string;
  grupo: Grupo;
  acao: Acao;
  nome: string | null;
  empresa: string | null;
  telefone: string | null;
  segmento: string | null;
  conversa_id: string | null;
  /** Desde quando o item espera (mensagem do cliente, repasse ou orçamento). */
  desde: string;
  ultima_do_cliente: string | null;
  repasse_motivo: string | null;
  valor: number | null;
  orcamento_numero: number | null;
  janela_aberta: boolean;
  janela_fecha_em: string | null;
  /** Só os grupos com prazo (cliente esperando e repasse novo) têm prazo. */
  prazo_em: string | null;
  atrasado: boolean;
  /** O que o vendedor fez antes com este item, se fez ("não atendeu ontem"). */
  acao_anterior: { tipo: TipoAcao; em: string } | null;
  /** Retorno que veio de uma ligação sem resposta. */
  retorno_por_ligacao: boolean;
}

export interface ContextoFila {
  agora: Date;
  /** Horário de cada vendedor (`sla_seller_config`), por id. */
  janelas: Map<string, Janela>;
}

// ── Prazo ──────────────────────────────────────────────────────────────────

/**
 * Até quando a primeira resposta está no prazo. No horário do vendedor: 15 min. Fora dele:
 * 30 min depois da próxima abertura (10h30 para quem abre às 10h). O horário vem da
 * configuração do vendedor, nunca fixo aqui (J2). Sem horário cadastrado: 15 min sempre.
 */
export function prazoDaResposta(chegou: Date, janela: Janela | undefined): Date {
  if (!janela || dentroDaJanela(chegou, janela)) return new Date(chegou.getTime() + PRAZO_NO_HORARIO_MIN * MINUTO);
  const abertura = proximaAbertura(chegou, janela);
  if (!abertura) return new Date(chegou.getTime() + PRAZO_NO_HORARIO_MIN * MINUTO);
  return new Date(abertura.getTime() + PRAZO_APOS_ABERTURA_MIN * MINUTO);
}

/** Primeiro minuto, depois de `desde`, em que o vendedor está no horário (até 15 dias à frente). */
function proximaAbertura(desde: Date, janela: Janela): Date | null {
  const PASSO = 15 * MINUTO;
  // Arredonda para o minuto cheio e anda de 15 em 15 min até cair dentro do horário…
  let t = Math.ceil(desde.getTime() / MINUTO) * MINUTO;
  const limite = t + 15 * 24 * HORA;
  while (t <= limite && !dentroDaJanela(new Date(t), janela)) t += PASSO;
  if (t > limite) return null;
  // …e volta minuto a minuto até a borda exata da abertura.
  while (dentroDaJanela(new Date(t - MINUTO), janela) && t - MINUTO > desde.getTime()) t -= MINUTO;
  return new Date(t);
}

// ── Datas em São Paulo ─────────────────────────────────────────────────────

/** São Paulo está em UTC−3 o ano todo (o horário de verão acabou em 2019). */
const OFFSET_SP_MIN = -180;
const fmtDiaSP = new Intl.DateTimeFormat("en-CA", { timeZone: "America/Sao_Paulo", year: "numeric", month: "2-digit", day: "2-digit" });
const DIA_SEMANA_SP = new Intl.DateTimeFormat("en-US", { timeZone: "America/Sao_Paulo", weekday: "short" });
const NUM_DIA: Record<string, number> = { Sun: 0, Mon: 1, Tue: 2, Wed: 3, Thu: 4, Fri: 5, Sat: 6 };

/** 'AAAA-MM-DD' do instante, em São Paulo. */
export function diaEmSaoPaulo(data: Date): string {
  return fmtDiaSP.format(data);
}

/** Soma dias corridos a um 'AAAA-MM-DD'. */
export function somarDias(dia: string, dias: number): string {
  const [a, m, d] = dia.split("-").map(Number);
  return new Date(Date.UTC(a, m - 1, d + dias)).toISOString().slice(0, 10);
}

/**
 * O instante em que um item adiado para `dia` volta: a abertura do horário do vendedor naquele
 * dia (J2: lido da configuração; sem configuração, 10h). Dia inválido lança erro.
 */
export function instanteDoRetorno(dia: string, janela: Janela | undefined): Date {
  const m = /^(\d{4})-(\d{2})-(\d{2})$/.exec(dia);
  if (!m) throw new Error(`dia inválido: ${dia}`);
  const [a, mes, d] = [Number(m[1]), Number(m[2]), Number(m[3])];
  const meiaNoite = Date.UTC(a, mes - 1, d);
  if (new Date(meiaNoite).toISOString().slice(0, 10) !== dia) throw new Error(`dia inválido: ${dia}`);
  const abertura = janela?.startMin ?? 600;
  return new Date(meiaNoite + (abertura - OFFSET_SP_MIN) * MINUTO);
}

/** Abertura do `n`-ésimo dia de trabalho do vendedor depois de `agora` ("não atendeu": 2). */
export function proximoDiaUtil(agora: Date, janela: Janela | undefined, n: number): Date {
  const dias = janela?.weekdays?.length ? janela.weekdays : [1, 2, 3, 4, 5];
  const folgas = new Set(janela?.excludedDates ?? []);
  let dia = diaEmSaoPaulo(agora);
  let contados = 0;
  for (let i = 0; i < 60 && contados < n; i++) {
    dia = somarDias(dia, 1);
    const semana = NUM_DIA[DIA_SEMANA_SP.format(new Date(instanteDoRetorno(dia, undefined).getTime()))] ?? -1;
    if (dias.includes(semana) && !folgas.has(dia)) contados++;
  }
  return instanteDoRetorno(dia, janela);
}

// ── Ações do vendedor ──────────────────────────────────────────────────────

export type EstadoDaAcao = "normal" | "oculto" | "retorno";

/**
 * O que a última ação do vendedor faz com o item agora.
 *   sem ação, ou o cliente escreveu depois dela  → normal
 *   encerrado                                     → oculto
 *   adiado / não atendeu, antes da data           → oculto
 *   adiado / não atendeu, data chegou             → retorno, até o vendedor escrever ao lead
 */
export function estadoDaAcao(l: LinhaFila, agora: Date): EstadoDaAcao {
  const em = ms(l.acao_em ?? null);
  if (!l.acao_tipo || em === null) return "normal";
  const cliente = ms(l.ultima_do_cliente_em);
  if (cliente !== null && cliente > em) return "normal";
  if (l.acao_tipo === "encerrado") return "oculto";
  const volta = ms(l.acao_retornar_em ?? null);
  if (volta === null) return "normal";
  if (volta > agora.getTime()) return "oculto";
  const vendedor = ms(l.ultima_do_vendedor_em ?? null);
  if (vendedor !== null && vendedor > volta) return "normal";
  return "retorno";
}

// ── Classificação ──────────────────────────────────────────────────────────

const ms = (iso: string | null): number | null => {
  if (!iso) return null;
  const t = new Date(iso).getTime();
  return Number.isNaN(t) ? null : t;
};

function classificar(l: LinhaFila, { agora, janelas }: ContextoFila): ItemFila | null {
  const agoraMs = agora.getTime();
  const ultimaCliente = ms(l.ultima_do_cliente_em);
  const repasse = ms(l.repasse_em);
  const orcamento = ms(l.orcamento_em);
  const fechaEm = ultimaCliente === null ? null : ultimaCliente + JANELA_WHATSAPP_HORAS * HORA;
  const janelaAberta = fechaEm !== null && fechaEm > agoraMs;
  const estado = estadoDaAcao(l, agora);
  if (estado === "oculto") return null;

  let grupo: Grupo;
  let acao: Acao;
  let desde: number;
  if (estado === "retorno") {
    // O vendedor marcou o dia: é compromisso dele, vem antes dos repasses.
    grupo = "retorno";
    acao = janelaAberta ? "responder" : "ligar";
    desde = ms(l.acao_retornar_em ?? null) ?? agoraMs;
  } else if (l.cliente_por_ultimo && ultimaCliente !== null) {
    grupo = "cliente_esperando";
    acao = "responder";
    desde = ultimaCliente;
  } else if (repasse !== null) {
    grupo = l.repasse_preso
      ? "preso"
      : agoraMs - repasse <= REPASSE_NOVO_HORAS * HORA ? "repasse_novo" : "repasse_atrasado";
    acao = "abrir_conversa";
    desde = repasse;
  } else if (orcamento !== null) {
    grupo = "proposta";
    acao = janelaAberta ? "responder" : "ligar";
    desde = orcamento;
  } else {
    return null;
  }

  const temPrazo = grupo === "cliente_esperando" || grupo === "repasse_novo";
  const prazo = temPrazo ? prazoDaResposta(new Date(desde), janelas.get(l.vendedor_id)) : null;

  return {
    lead_id: l.lead_id,
    vendedor_id: l.vendedor_id,
    grupo,
    acao,
    nome: l.nome,
    empresa: l.empresa,
    telefone: l.telefone,
    segmento: l.segmento,
    conversa_id: l.conversa_id,
    desde: new Date(desde).toISOString(),
    ultima_do_cliente: l.ultima_do_cliente,
    repasse_motivo: l.repasse_motivo,
    valor: l.orcamento_valor === null ? null : Number(l.orcamento_valor),
    orcamento_numero: l.orcamento_numero,
    janela_aberta: janelaAberta,
    janela_fecha_em: janelaAberta && fechaEm !== null ? new Date(fechaEm).toISOString() : null,
    prazo_em: prazo ? prazo.toISOString() : null,
    atrasado: prazo !== null && prazo.getTime() < agoraMs,
    acao_anterior: l.acao_tipo && l.acao_em ? { tipo: l.acao_tipo, em: l.acao_em } : null,
    retorno_por_ligacao: grupo === "retorno" && l.acao_tipo === "nao_atendeu",
  };
}

function comparar(a: ItemFila, b: ItemFila): number {
  const porGrupo = GRUPOS.indexOf(a.grupo) - GRUPOS.indexOf(b.grupo);
  if (porGrupo !== 0) return porGrupo;
  const maisAntigo = a.desde.localeCompare(b.desde);
  switch (a.grupo) {
    case "cliente_esperando":
      // Janela aberta primeiro (a que fecha antes no topo); depois quem espera há mais tempo.
      if (a.janela_aberta !== b.janela_aberta) return a.janela_aberta ? -1 : 1;
      return maisAntigo;
    case "preso":
      return -maisAntigo;
    case "proposta":
      return (b.valor ?? 0) - (a.valor ?? 0) || maisAntigo;
    default:
      return maisAntigo;
  }
}

/** A fila pronta: um item por lead e vendedor, no grupo mais alto, já na ordem de atendimento. */
export function montarFila(linhas: LinhaFila[], ctx: ContextoFila): ItemFila[] {
  const porChave = new Map<string, ItemFila>();
  for (const linha of linhas) {
    const item = classificar(linha, ctx);
    if (!item) continue;
    const chave = `${item.vendedor_id}:${item.lead_id}`;
    const atual = porChave.get(chave);
    if (!atual || comparar(item, atual) < 0) porChave.set(chave, item);
  }
  return [...porChave.values()].sort((a, b) => comparar(a, b) || a.lead_id.localeCompare(b.lead_id));
}

export function contarPorGrupo(itens: ItemFila[]): Record<Grupo, number> {
  const contagem: Record<Grupo, number> = {
    cliente_esperando: 0, retorno: 0, repasse_novo: 0, repasse_atrasado: 0, preso: 0, proposta: 0,
  };
  for (const item of itens) contagem[item.grupo] += 1;
  return contagem;
}

// ── Permissão ──────────────────────────────────────────────────────────────

/**
 * De quem é a fila que este login pode ler (N53). Vendedor: sempre a própria, peça o que pedir.
 * Administrador: a de todos (`null`) ou a de um vendedor.
 */
export function vendedorDaFila(
  { userId, admin, pedido }: { userId: string; admin: boolean; pedido: string | null | undefined },
): string | null {
  if (!admin) return userId;
  if (!pedido || pedido === "todos") return null;
  return pedido;
}
