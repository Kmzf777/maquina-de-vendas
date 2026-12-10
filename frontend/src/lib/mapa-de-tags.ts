/**
 * Ligações lead → tag, lidas por inteiro (S14, 07/12/2026).
 *
 * /leads e /qualificacao montam o mapa de tags com a tabela `lead_tags` toda. Com um pedido só o
 * PostgREST devolvia 1.000 das 6.519 linhas e a maioria dos leads aparecia sem tag.
 */
import type { SupabaseClient } from "@supabase/supabase-js";
import { lerEmPaginas } from "@/lib/ler-em-paginas";

export interface LeadTag {
  lead_id: string;
  tag_id: string;
}

/** Todas as linhas de `lead_tags`. Lança `LeituraIncompletaError` se alguma página falhar. */
export function lerLeadTags(supabase: SupabaseClient): Promise<LeadTag[]> {
  return lerEmPaginas<LeadTag>(
    () =>
      supabase
        .from("lead_tags")
        .select("lead_id, tag_id")
        // (lead_id, tag_id) é a chave primária: ordem estável entre páginas.
        .order("lead_id", { ascending: true })
        .order("tag_id", { ascending: true }),
    { rotulo: "tags dos leads", chave: (l) => `${l.lead_id}|${l.tag_id}` },
  );
}
