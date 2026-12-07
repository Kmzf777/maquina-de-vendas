/**
 * Regras puras do pop-up de repasse (decisões E24 e E27 do Rafael, 05/12/2026).
 *
 * Quando um lead é repassado ao vendedor, o CRM avisa na hora para ele começar a atender.
 * Aqui mora só a decisão (o que vira pop-up, o que vai calado para a lista, o que espera o
 * horário); rede, som e tela ficam no hook e no componente.
 *
 * Três situações por repasse, guardadas no navegador por usuário:
 * - `popup`: chegou no horário do vendedor e tinha menos de 10 min quando foi visto;
 * - `lista`: adiado ("Depois"), antigo, ou já reconhecido no resumo;
 * - `fora`:  chegou fora do horário e ainda não foi reconhecido (entra no resumo).
 *
 * O horário vem de `sla_seller_config` (+ `sla_overrides`), nunca fixo aqui.
 */

export interface RepassePendente {
  /** id do evento `lead_events.repasse`: um por repasse, é a chave contra duplicado. */
  id: string;
  lead_id: string;
  primeiro_nome: string;
  segmento: string | null;
  motivo_codigo: string | null;
  motivo: string | null;
  qualificado_regra: boolean | null;
  pediu_humano: boolean | null;
  resumo: string | null;
  occurred_at: string;
  vendedor_id: string | null;
  vendedor: string | null;
  /** O usuário logado é o responsável deste repasse (som e notificação só para ele). */
  meu: boolean;
}

export interface Janela {
  /** Minutos desde a meia-noite, em São Paulo. Início incluído, fim excluído. */
  startMin: number;
  endMin: number;
  /** 0 = domingo … 6 = sábado. */
  weekdays: number[];
  /** 'AAAA-MM-DD' em São Paulo: dias sem expediente. */
  excludedDates: string[];
}

export type Situacao = "popup" | "lista" | "fora";
export type Estado = Record<string, Situacao>;

/** Repasse mais velho que isto, visto pela primeira vez, vai direto para a lista. */
export const POPUP_MAX_MINUTOS = 10;
/** Pop-ups empilhados na tela; o excedente aparece no contador. */
export const MAX_POPUPS = 3;

const SITUACOES: readonly string[] = ["popup", "lista", "fora"];
const TZ = "America/Sao_Paulo";
const DIAS: Record<string, number> = { Sun: 0, Mon: 1, Tue: 2, Wed: 3, Thu: 4, Fri: 5, Sat: 6 };

// ── Rótulos ────────────────────────────────────────────────────────────────

export function primeiroNome(nome: string | null | undefined): string {
  const primeiro = (nome ?? "").trim().split(/\s+/)[0] ?? "";
  if (!/\p{L}/u.test(primeiro)) return "Lead";
  return primeiro.charAt(0).toUpperCase() + primeiro.slice(1).toLowerCase();
}

const SEGMENTOS: Record<string, string> = {
  atacado: "Atacado",
  private_label: "Private label",
  exportacao: "Exportação",
  consumo: "Consumo",
};

export function rotuloSegmento(segmento: string | null | undefined): string {
  if (!segmento) return "Sem ramo";
  return SEGMENTOS[segmento] ?? segmento;
}

// Vocabulário fechado de `backend/app/leads/repasse.py` (MOTIVOS_CODIGO).
const MOTIVOS: Record<string, string> = {
  fim_dos_botoes: "respondeu as perguntas da Valéria",
  pediu_vendedor: "pediu para falar com o vendedor",
  ruido: "a Valéria não entendeu a resposta",
  circuit_breaker: "conversa longa com a IA, sem fechar",
  objecao_preco: "achou o preço alto",
  kit_amostra: "quer amostra",
  automatico: "parou de responder à Valéria",
  ia_qualificado: "qualificado pela IA",
};

export function rotuloMotivo(codigo: string | null | undefined, qualificadoRegra: boolean | null | undefined): string {
  if (qualificadoRegra) return "qualificado pela Valéria";
  return MOTIVOS[codigo ?? ""] ?? "repassado ao vendedor";
}

export function haQuanto(ms: number): string {
  const min = Math.floor(ms / 60_000);
  if (min < 1) return "agora";
  if (min < 60) return `há ${min} min`;
  const h = Math.floor(min / 60);
  if (h < 24) return `há ${h} h`;
  const d = Math.floor(h / 24);
  return `há ${d} ${d === 1 ? "dia" : "dias"}`;
}

/**
 * O que o lead respondeu, tirado da nota de transbordo que o fluxo de botões grava
 * (`button_flow/valeria_resumo.resumo`): sem o cabeçalho "[TRANSBORDO p/ …]" e sem o
 * "Estado: …" do fim. Nota sem respostas → null.
 */
export function resumoDaNota(conteudo: string | null | undefined): string | null {
  if (!conteudo) return null;
  const inicio = conteudo.search(/📋|✍/u);
  if (inicio < 0) return null;
  let texto = conteudo.slice(inicio);
  const fim = texto.indexOf("Estado:");
  if (fim >= 0) texto = texto.slice(0, fim);
  texto = texto
    .replace(/📋\s*Respondeu nos botões\s*—\s*/u, "")
    .replace(/✍️?\s*Digitou\s*—\s*/u, "Digitou: ")
    .trim();
  return texto || null;
}

// ── Horário do vendedor ────────────────────────────────────────────────────

const fmtSP = new Intl.DateTimeFormat("en-US", {
  timeZone: TZ, weekday: "short", year: "numeric", month: "2-digit", day: "2-digit",
  hour: "2-digit", minute: "2-digit", hourCycle: "h23",
});

export function dentroDaJanela(data: Date, janela: Janela): boolean {
  const p: Record<string, string> = {};
  for (const parte of fmtSP.formatToParts(data)) p[parte.type] = parte.value;
  const dia = DIAS[p.weekday] ?? -1;
  if (!janela.weekdays.includes(dia)) return false;
  if (janela.excludedDates.includes(`${p.year}-${p.month}-${p.day}`)) return false;
  const minutos = (parseInt(p.hour, 10) % 24) * 60 + parseInt(p.minute, 10);
  return minutos >= janela.startMin && minutos < janela.endMin;
}

/** Vendedor sem janela cadastrada não tem "fora do horário": avisa sempre. */
function noHorario(data: Date, vendedorId: string | null, janelas: Map<string, Janela>): boolean {
  const janela = vendedorId ? janelas.get(vendedorId) : undefined;
  return !janela || dentroDaJanela(data, janela);
}

// ── Estado ─────────────────────────────────────────────────────────────────

export interface Contexto {
  agora: Date;
  janelas: Map<string, Janela>;
}

/**
 * Aplica a resposta da rota ao estado guardado. Repasse já conhecido mantém a situação
 * (nunca avisa duas vezes); repasse que saiu da resposta (respondido ou velho) é esquecido.
 * `novosPopups` são os que acabaram de virar pop-up: é para eles que o som toca.
 */
export function avancarEstado(
  anterior: Estado,
  repasses: RepassePendente[],
  { agora, janelas }: Contexto,
): { estado: Estado; novosPopups: RepassePendente[] } {
  const estado: Estado = {};
  const novosPopups: RepassePendente[] = [];
  for (const r of repasses) {
    const conhecida = anterior[r.id];
    if (conhecida) {
      estado[r.id] = conhecida;
      continue;
    }
    const chegou = new Date(r.occurred_at);
    if (!noHorario(chegou, r.vendedor_id, janelas)) {
      estado[r.id] = "fora";
    } else if (agora.getTime() - chegou.getTime() <= POPUP_MAX_MINUTOS * 60_000) {
      estado[r.id] = "popup";
      novosPopups.push(r);
    } else {
      estado[r.id] = "lista";
    }
  }
  return { estado, novosPopups };
}

export interface Visao {
  popups: RepassePendente[];
  /** Lista "esperando atendimento": adiados, de fora do horário e o excedente de pop-ups. */
  esperando: RepassePendente[];
  /** Quantos chegaram fora do horário e ainda não foram reconhecidos. */
  fora: number;
  mostrarResumo: boolean;
}

export function montarVisao(
  estado: Estado,
  repasses: RepassePendente[],
  { agora, janelas, aberturaPendente }: Contexto & { aberturaPendente: boolean },
): Visao {
  const ordenados = [...repasses].sort((a, b) => a.occurred_at.localeCompare(b.occurred_at));
  const emPopup = ordenados.filter((r) => estado[r.id] === "popup");
  const popups = emPopup.slice(0, MAX_POPUPS);
  const naTela = new Set(popups.map((r) => r.id));
  const esperando = ordenados.filter((r) => estado[r.id] && !naTela.has(r.id));
  const deFora = ordenados.filter((r) => estado[r.id] === "fora");
  // O resumo aparece quando o vendedor abre o CRM ou quando o horário dele começa.
  const mostrarResumo =
    deFora.length > 0 && (aberturaPendente || deFora.some((r) => noHorario(agora, r.vendedor_id, janelas)));
  return { popups, esperando, fora: deFora.length, mostrarResumo };
}

// ── Navegador ──────────────────────────────────────────────────────────────

const chave = (userId: string) => `crm:repasse-popup:v1:${userId}`;

export function lerEstado(storage: Pick<Storage, "getItem">, userId: string): Estado {
  try {
    const cru = JSON.parse(storage.getItem(chave(userId)) ?? "{}") as unknown;
    if (!cru || typeof cru !== "object") return {};
    const estado: Estado = {};
    for (const [id, situacao] of Object.entries(cru as Record<string, unknown>)) {
      if (typeof situacao === "string" && SITUACOES.includes(situacao)) estado[id] = situacao as Situacao;
    }
    return estado;
  } catch {
    return {};
  }
}

export function gravarEstado(storage: Pick<Storage, "setItem">, userId: string, estado: Estado): void {
  try {
    storage.setItem(chave(userId), JSON.stringify(estado));
  } catch {
    // Armazenamento cheio ou bloqueado: o pop-up segue funcionando só nesta aba.
  }
}

export function chaveDoEstado(userId: string): string {
  return chave(userId);
}
