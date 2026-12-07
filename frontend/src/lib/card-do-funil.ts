/**
 * O que o vendedor lê no card do funil (S13, decisão H11 de 07/12/2026).
 *
 * O repasse grava `deals.title` como "<vendedor> - <motivo>", e o motivo é texto de
 * auditoria ("bot de botões da ValerIA: card retroativo do repasse de 2026-11-16",
 * "handoff verbalizado sem tool-call"). As views reconhecem o repasse por esse texto
 * (`motivo ILIKE 'bot de bot%'`), então ele continua gravado como está: a tradução é só de
 * tela, e vale para os cards antigos e para os novos. Nada aqui escreve no banco.
 */
import { DEAL_CATEGORIES, LP_ORIGINS } from "@/lib/constants";
import { PIPELINE_DEGUSTACAO } from "@/lib/degustacao";
import { segmentoDoLead } from "@/lib/segmento";

interface LeadDoCard {
  name?: string | null;
  company?: string | null;
  nome_fantasia?: string | null;
  phone?: string | null;
  notes?: string | null;
  segmento?: string | null;
  stage?: string | null;
}

const limpo = (v: string | null | undefined): string => (v ?? "").trim();

/** Quem é o lead. Sem lead carregado, o título gravado. */
export function nomeDoCard(deal: { title?: string | null; leads?: LeadDoCard | null }): string {
  const l = deal.leads;
  return (
    limpo(l?.name) || limpo(l?.company) || limpo(l?.nome_fantasia) || limpo(l?.phone) || limpo(deal.title) || "—"
  );
}

// ── Motivo ───────────────────────────────────────────────────────────────────

/** "<quem recebe> - " no começo do título do repasse. */
const PREFIXO_VENDEDOR = /^(jo[aã]o br[aá]s|vendedor|arthur[^-]*?)\s+-\s+/i;
const PREFIXO_RETOMADA = /^jo[aã]o \(retomada\)\s+-\s+/i;
const PREFIXO_FLUXO = /^bot de bot[oõ]es da valeria:\s*/i;
const SEM_RAMO = /\s*\(pediu humano, sem ramo\)\s*$/i;

function diaMes(iso: string): string {
  const [, mes, dia] = iso.split("-");
  return `${dia}/${mes}`;
}

function maiuscula(v: string): string {
  return v ? v.charAt(0).toUpperCase() + v.slice(1) : v;
}

/** Motivo de repasse (já sem vendedor e sem fluxo) em português de vendedor. */
function traduzirMotivo(motivo: string): string {
  const m = motivo.toLowerCase();
  let achado: RegExpMatchArray | null;

  if (m.startsWith("lead pediu atendimento do vendedor")) return "Pediu para falar com o vendedor";
  if ((achado = m.match(/card retroativo do repasse de (\d{4}-\d{2}-\d{2})/))) {
    return `Repassado pela Valéria em ${diaMes(achado[1])}`;
  }
  if ((achado = m.match(/resgate — preso em \S+ sem resposta desde (\d{4}-\d{2}-\d{2})/))) {
    return `Estava parado com a Valéria desde ${diaMes(achado[1])}`;
  }
  if (m.startsWith("automático — parado")) return "Parou de responder à Valéria";
  if (m.startsWith("tabela indisponível")) return "Valéria não tinha a tabela de preços: atender direto";
  if (m.startsWith("ia temporariamente indispon")) return "Valéria estava fora do ar: atender direto";
  if (m.startsWith("handoff verbalizado")) return "A Valéria avisou que ia passar para o vendedor";
  if (m.includes("qualificado inativo pos-catalogo")) return "Qualificado; parou depois de receber o catálogo";
  if ((achado = motivo.match(/âncoras:\s*finalidade=(.*?)\s*\/\s*volume=(.*)$/i))) {
    return `Qualificado: ${achado[1].trim()}, ${achado[2].trim()}`;
  }
  // Motivo livre escrito pela IA ("private label qualificado"): só tira o jargão.
  return maiuscula(motivo.replace(/handoff proativo —\s*/gi, "").replace(/handoff/gi, "repasse").trim());
}

/**
 * Por que o card chegou, para a segunda linha do card. `nomeLead` evita repetir o nome
 * quando o título já começa com ele ("Empório X - Degustação"). `null` = nada a dizer.
 */
export function motivoDoCard(titulo: string | null | undefined, nomeLead?: string | null): string | null {
  let t = limpo(titulo);
  if (!t) return null;

  const pagina = t.match(/^landing page(?:\s+-\s+(.+))?$/i);
  if (pagina) {
    const origem = limpo(pagina[1]);
    if (!origem) return "Veio de uma página do site";
    const rotulo = LP_ORIGINS.find((o) => o.key === origem)?.label ?? origem;
    return `Veio da página de ${rotulo}`;
  }

  if (PREFIXO_RETOMADA.test(t)) return `Voltou a falar: ${t.replace(PREFIXO_RETOMADA, "")}`;

  const eraRepasse = PREFIXO_VENDEDOR.test(t);
  if (eraRepasse) {
    t = t.replace(PREFIXO_VENDEDOR, "");
    const semRamo = SEM_RAMO.test(t);
    const base = traduzirMotivo(t.replace(SEM_RAMO, "").replace(PREFIXO_FLUXO, ""));
    return semRamo ? `${base}, sem dizer o ramo` : base;
  }

  const nome = limpo(nomeLead);
  if (nome && t.toLowerCase().startsWith(nome.toLowerCase())) {
    const resto = t.slice(nome.length).replace(/^\s*[-—:]\s*/, "").trim();
    return resto || null;
  }
  return t;
}

// ── Ramo ─────────────────────────────────────────────────────────────────────

export interface SegmentoDoCard {
  key: string;
  label: string;
  color: string;
}

/**
 * Ramo para a etiqueta do card: a categoria do card; sem ela, o segmento do lead.
 * `"a_definir"` = sabemos que falta; `null` = não dá para afirmar (lead não carregado).
 * Na Degustação só a categoria conta: é ela que decide a Reposição de destino (S3a, K8/E17).
 */
export function segmentoDoCard(deal: {
  category?: string | null;
  pipeline_id?: string | null;
  leads?: LeadDoCard | null;
}): SegmentoDoCard | "a_definir" | null {
  const daCategoria = DEAL_CATEGORIES.find((c) => c.key === deal.category);
  if (daCategoria) return daCategoria;
  if (deal.pipeline_id === PIPELINE_DEGUSTACAO) return "a_definir";
  if (!deal.leads) return null;
  const doLead = DEAL_CATEGORIES.find((c) => c.key === segmentoDoLead(deal.leads));
  return doLead ?? "a_definir";
}

// ── Nota de repasse ──────────────────────────────────────────────────────────

const CABECALHO_REPASSE = "[TRANSBORDO";

/**
 * Uma linha do que o lead respondeu à Valéria, tirada da nota de repasse mais recente em
 * `leads.notes` (formato de `button_flow/valeria_resumo.resumo`). Sem nota de repasse: null.
 */
export function resumoDoRepasse(notas: string | null | undefined): string | null {
  if (!notas) return null;
  const linha = notas.split("\n").reverse().find((l) => l.includes(CABECALHO_REPASSE));
  if (!linha) return null;
  if (linha.includes("Nenhuma qualificação por conversa")) return "Sem respostas à Valéria: abordar direto.";
  const inicio = linha.search(/📋|✍/u);
  if (inicio < 0) return null;
  let texto = linha.slice(inicio);
  const fim = texto.indexOf("Estado:");
  if (fim >= 0) texto = texto.slice(0, fim);
  texto = texto
    .replace(/📋\s*Respondeu nos botões\s*—\s*/u, "")
    .replace(/✍️?\s*Digitou\s*—\s*/u, "Digitou: ")
    .trim();
  return texto || null;
}

/**
 * As observações do lead para LEITURA: a nota de repasse sem o jargão de auditoria. O texto
 * gravado não muda (a edição continua mostrando o original).
 */
export function observacoesLegiveis(notas: string | null | undefined): string {
  if (!notas) return "";
  return notas
    .split("\n")
    .filter((l) => !l.includes("[VALERIA BOTÕES] Bot saiu de cena"))
    .map((l) =>
      l
        .replace(/\[TRANSBORDO p\/ ([^\]]+)\]\s*/g, "Repassado para $1: ")
        .replace(/bot de bot[oõ]es da ValerIA:\s*/gi, "")
        .replace(/Estado: QUALIFICADO pela regra/g, "Situação: qualificado pela Valéria")
        .replace(/Estado: repassado sem qualificar/g, "Situação: repassado sem qualificar")
        .replace(/, PEDIU HUMANO/g, ", pediu para falar com o vendedor"),
    )
    .join("\n");
}
