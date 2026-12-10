/**
 * Leitura, no servidor, do painel das pesquisas (S17, 07/12/2026).
 *
 * `pesquisa_respostas` só é lida pelo service role (RLS ligada, sem política): a rota confere o
 * login e decide o que cabe a ele. Vendedor vê só as linhas dele (`vendedor_id`); admin vê todas.
 * Lê em páginas de 1.000, porque o PostgREST corta toda resposta nesse número (S14).
 */
import type { SupabaseClient } from "@supabase/supabase-js";
import {
  resumirKit, resumirNpsPorSegmento, resumirPerda,
  type LinhaPesquisa, type NpsPorSegmento, type ResumoKit, type ResumoPerda,
} from "@/lib/pesquisas";

export const PERIODOS = [30, 90, 180] as const;
export type Periodo = (typeof PERIODOS)[number];
const PERIODO_PADRAO: Periodo = 90;
const PAGINA = 1000;
/** Trava de segurança: 50 páginas (50 mil linhas) é muito acima do que as pesquisas produzem. */
const MAX_PAGINAS = 50;

export interface Pesquisas {
  papel: "admin" | "vendedor";
  dias: Periodo;
  perda: ResumoPerda;
  /** Dois NPS (H59). A tela deles é a aba NPS do /trafego (H57), não /pesquisas. */
  nps: NpsPorSegmento;
  kit: ResumoKit;
  gerada_em: string;
}

export function diasDoPeriodo(valor: string | null | undefined): Periodo {
  const n = Number(valor);
  return (PERIODOS as readonly number[]).includes(n) ? (n as Periodo) : PERIODO_PADRAO;
}

/** O período do /trafego ("7d", "30d", "90d"; vazio no "por mês"/"personalizado") → 30, 90 ou 180. */
export function diasDaTelaDeTrafego(period: string | null | undefined): Periodo {
  const n = Number(String(period ?? "").replace(/d$/, ""));
  if (!Number.isFinite(n) || n <= 0) return PERIODO_PADRAO;
  return n <= 30 ? 30 : n <= 90 ? 90 : 180;
}

interface LinhaDoBanco extends Omit<LinhaPesquisa, "nome"> {
  vendedor_id: string | null;
  leads: { name: string | null } | Array<{ name: string | null }> | null;
}

const COLUNAS =
  "id, lead_id, vendedor_id, tipo, status, enviada_em, respondida_em, escolha, motivo_code, concorrente, " +
  "nota, faixa, comentario, quer_voltar, chamar_em, segmento, leads(name)";

function nomeDoLead(leads: LinhaDoBanco["leads"]): string | null {
  if (Array.isArray(leads)) return leads[0]?.name ?? null;
  return leads?.name ?? null;
}

export async function buscarPesquisas(
  sb: SupabaseClient,
  { userId, admin, dias, agora }: { userId: string; admin: boolean; dias: Periodo; agora: Date },
): Promise<Pesquisas> {
  const desde = new Date(agora.getTime() - dias * 86_400_000).toISOString();
  const cruas: LinhaDoBanco[] = [];
  for (let pagina = 0; pagina < MAX_PAGINAS; pagina += 1) {
    let consulta = sb.from("pesquisa_respostas").select(COLUNAS).gte("enviada_em", desde);
    if (!admin) consulta = consulta.eq("vendedor_id", userId);
    const { data, error } = await consulta
      .order("enviada_em", { ascending: false })
      .range(pagina * PAGINA, pagina * PAGINA + PAGINA - 1);
    if (error) throw new Error(error.message);
    const lote = (data ?? []) as unknown as LinhaDoBanco[];
    cruas.push(...lote);
    if (lote.length < PAGINA) break;
  }

  // Segunda tranca: mesmo que o banco devolvesse linha de outro vendedor, ela não sai daqui.
  const permitidas = admin ? cruas : cruas.filter((l) => l.vendedor_id === userId);
  const linhas: LinhaPesquisa[] = permitidas.map(({ leads, ...resto }) => ({
    ...resto,
    nome: nomeDoLead(leads),
  }));

  return {
    papel: admin ? "admin" : "vendedor",
    dias,
    perda: resumirPerda(linhas),
    nps: resumirNpsPorSegmento(linhas),
    kit: resumirKit(linhas),
    gerada_em: agora.toISOString(),
  };
}
