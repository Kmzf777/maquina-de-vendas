/**
 * Leitura, no servidor, do alerta de ciclo (decisões 34, A4 e H50).
 *
 * Os fatos vêm da função `alerta_de_ciclo_fatos` do banco (uma chamada; ela cruza vendas, itens,
 * mensagens, orçamentos e cards, o que não cabe numa consulta pelo PostgREST). Estado, ciclo e
 * ordem são decididos em `lib/alerta-ciclo.ts`. Só leitura.
 *
 * Quem lê: administrador, ou vendedor ativo que atende no CRM (hoje, o João). Erro do banco
 * vira erro: "lista vazia" diria ao João que a carteira está em dia.
 */
import type { SupabaseClient } from "@supabase/supabase-js";
import { montarAlertas, type AlertasMontados, type LinhaCiclo } from "@/lib/alerta-ciclo";

/** A função do banco devolve no máximo isto; chegar aqui é sinal de que falta cliente. */
export const TETO_DA_LEITURA = 2000;

export class SemPermissaoAlertaCiclo extends Error {
  constructor() {
    super("sem permissão para ler o alerta de ciclo");
    this.name = "SemPermissaoAlertaCiclo";
  }
}

export interface AlertasDeCiclo extends Omit<AlertasMontados, "itens"> {
  papel: "admin" | "vendedor";
  /** Só para o admin: todos os clientes do alerta, para acompanhar. */
  itens?: AlertasMontados["itens"];
  cortada: boolean;
  gerada_em: string;
}

async function linhas<T>(consulta: PromiseLike<{ data: unknown; error: { message: string } | null }>): Promise<T[]> {
  const { data, error } = await consulta;
  if (error) throw new Error(error.message);
  return (data ?? []) as T[];
}

function normalizar(l: LinhaCiclo): LinhaCiclo {
  return {
    ...l,
    n_pedidos: Number(l.n_pedidos) || 0,
    valor_12m: l.valor_12m === null || l.valor_12m === undefined ? null : Number(l.valor_12m),
    dias_pedido: (l.dias_pedido ?? []).map((d) => String(d).slice(0, 10)),
    adiar_ate: l.adiar_ate ? String(l.adiar_ate).slice(0, 10) : null,
    eh_pdm: Boolean(l.eh_pdm),
    opt_out: Boolean(l.opt_out),
  };
}

/** Admin, ou vendedor ativo que atende no CRM. Vale para ler e para os botões. */
export async function podeUsarAlertaCiclo(
  sb: SupabaseClient, { userId, admin }: { userId: string; admin: boolean },
): Promise<boolean> {
  if (admin) return true;
  const vendedores = await linhas<{ id: string; ativo: boolean | null; atende_no_crm: boolean | null }>(
    sb.from("vendedores").select("id, ativo, atende_no_crm"),
  );
  const eu = vendedores.find((v) => v.id === userId);
  return Boolean(eu && eu.ativo !== false && eu.atende_no_crm !== false);
}

export async function buscarAlertasDeCiclo(
  sb: SupabaseClient,
  { userId, admin, agora }: { userId: string; admin: boolean; agora: Date },
): Promise<AlertasDeCiclo> {
  if (!(await podeUsarAlertaCiclo(sb, { userId, admin }))) throw new SemPermissaoAlertaCiclo();

  const cruas = await linhas<LinhaCiclo>(sb.rpc("alerta_de_ciclo_fatos"));
  const { itens, ...resto } = montarAlertas(cruas.map(normalizar), agora);
  return {
    ...resto,
    ...(admin ? { itens } : {}),
    papel: admin ? "admin" : "vendedor",
    cortada: cruas.length >= TETO_DA_LEITURA,
    gerada_em: agora.toISOString(),
  };
}
