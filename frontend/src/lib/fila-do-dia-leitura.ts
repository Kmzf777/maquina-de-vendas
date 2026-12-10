/**
 * Leitura, no servidor, da fila do dia (decisões 28, 30, N53).
 *
 * Por que no servidor: a fila cruza repasse (conversa no número da Valéria, que o login do
 * vendedor não lê), mensagens, orçamentos e vendas. A rota confere o login e devolve só a fila
 * que cabe a ele. Os fatos vêm da função `fila_do_dia` do banco (uma chamada, já limitada aos
 * candidatos); grupo, ordem e prazo são decididos em `lib/fila-do-dia.ts`. Só leitura.
 */
import type { SupabaseClient } from "@supabase/supabase-js";
import {
  contarPorGrupo, montarFila, vendedorDaFila, type Grupo, type ItemFila, type LinhaFila,
} from "@/lib/fila-do-dia";
import type { Janela } from "@/lib/repasse-popup";

/** A função do banco devolve no máximo isto; chegar aqui é sinal de fila fora de controle. */
export const TETO_DA_FILA = 1000;

export interface FilaDoDia {
  papel: "admin" | "vendedor";
  /** De quem é a fila devolvida; `null` = de todos (só admin). */
  vendedor_id: string | null;
  /** Vendedores que atendem no CRM, para o seletor do admin. */
  vendedores: Array<{ id: string; nome: string }>;
  itens: ItemFila[];
  contagem: Record<Grupo, number>;
  atrasados: number;
  /** A resposta bateu no teto: pode haver item fora. A tela avisa em vez de esconder. */
  cortada: boolean;
  gerada_em: string;
}

async function linhas<T>(consulta: PromiseLike<{ data: unknown; error: { message: string } | null }>): Promise<T[]> {
  const { data, error } = await consulta;
  if (error) throw new Error(error.message);
  return (data ?? []) as T[];
}

function diasEntre(inicio: string, fim: string): string[] {
  const dias: string[] = [];
  const ultimo = new Date(`${fim}T12:00:00Z`).getTime();
  for (let t = new Date(`${inicio}T12:00:00Z`).getTime(); t <= ultimo && dias.length < 400; t += 86_400_000) {
    dias.push(new Date(t).toISOString().slice(0, 10));
  }
  return dias;
}

export async function buscarFilaDoDia(
  sb: SupabaseClient,
  { userId, admin, pedido, agora }: { userId: string; admin: boolean; pedido: string | null | undefined; agora: Date },
): Promise<FilaDoDia> {
  const vendedorId = vendedorDaFila({ userId, admin, pedido });

  const [cruas, vendedores, configs, overrides] = await Promise.all([
    linhas<LinhaFila>(sb.rpc("fila_do_dia", { p_vendedor: vendedorId })),
    linhas<{ id: string; nome: string | null; ativo: boolean | null; atende_no_crm: boolean | null }>(
      sb.from("vendedores").select("id, nome, ativo, atende_no_crm"),
    ),
    linhas<{ user_id: string; window_start_minute: number; window_end_minute: number; active_weekdays: number[] }>(
      sb.from("sla_seller_config")
        .select("user_id, window_start_minute, window_end_minute, active_weekdays")
        .eq("active", true),
    ),
    linhas<{ user_id: string | null; start_date: string; end_date: string }>(
      sb.from("sla_overrides").select("user_id, start_date, end_date"),
    ),
  ]);

  const janelas = new Map<string, Janela>(
    configs.map((c) => [c.user_id, {
      startMin: c.window_start_minute,
      endMin: c.window_end_minute,
      weekdays: c.active_weekdays ?? [],
      excludedDates: overrides
        .filter((o) => o.user_id === null || o.user_id === c.user_id)
        .flatMap((o) => diasEntre(o.start_date, o.end_date)),
    }]),
  );

  // Segunda tranca: mesmo que o banco devolvesse linha de outro vendedor, ela não sai daqui.
  const permitidas = vendedorId === null ? cruas : cruas.filter((l) => l.vendedor_id === vendedorId);
  const itens = montarFila(permitidas, { agora, janelas });

  return {
    papel: admin ? "admin" : "vendedor",
    vendedor_id: vendedorId,
    vendedores: vendedores
      .filter((v) => v.ativo !== false && v.atende_no_crm !== false)
      .map((v) => ({ id: v.id, nome: v.nome ?? "Vendedor" }))
      .sort((a, b) => a.nome.localeCompare(b.nome)),
    itens,
    contagem: contarPorGrupo(itens),
    atrasados: itens.filter((i) => i.atrasado).length,
    cortada: cruas.length >= TETO_DA_FILA,
    gerada_em: agora.toISOString(),
  };
}
