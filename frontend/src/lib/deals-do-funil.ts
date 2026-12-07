/**
 * Leitura dos cards do quadro de funis (H1c, 07/12/2026).
 *
 * O PostgREST corta toda resposta em 1.000 linhas, sem avisar. Com um pedido só, um funil com
 * mais de 1.000 cards aparecia com "Total de deals: 1000" e os cards mexidos há mais tempo
 * ficavam fora do quadro. Aqui a leitura pede página por página até acabar.
 */
import type { SupabaseClient } from "@supabase/supabase-js";
import type { Deal } from "@/lib/types";

/** Tamanho da página: igual ao teto do servidor. Menos que isso só aumenta o número de pedidos. */
export const PAGINA_DEALS = 1000;

/** Freio contra laço sem fim (200 mil cards); passar disso é erro, não corte calado. */
const MAX_PAGINAS = 200;

const COLUNAS =
  "*, leads(id, name, company, phone, nome_fantasia, notes, segmento, stage), pipeline_stages(id, label, key, dot_color, order_index, is_protected)";

/**
 * Todos os cards do funil (ou de todos os funis, sem `pipelineId`), do mais recente para o mais
 * antigo. Devolve `null` se alguma página falhar: quadro pela metade não se mostra como inteiro.
 */
export async function buscarDealsDoFunil(
  supabase: SupabaseClient,
  pipelineId?: string | null,
): Promise<Deal[] | null> {
  const todos: Deal[] = [];
  const vistos = new Set<string>();

  for (let pagina = 0; pagina < MAX_PAGINAS; pagina++) {
    const de = pagina * PAGINA_DEALS;
    // `id` desempata `updated_at` igual (acertos em lote gravam centenas de cards no mesmo
    // instante): sem ele a ordem entre páginas não é estável e um card pode sumir ou repetir.
    let consulta = supabase
      .from("deals")
      .select(COLUNAS)
      .order("updated_at", { ascending: false })
      .order("id", { ascending: true });
    if (pipelineId) consulta = consulta.eq("pipeline_id", pipelineId);

    const { data, error } = await consulta.range(de, de + PAGINA_DEALS - 1);
    if (error || !data) {
      console.error("[deals-do-funil] leitura falhou na página", pagina, error?.message);
      return null;
    }

    // Um card alterado entre duas páginas pode voltar na seguinte: entra uma vez só.
    for (const deal of data as unknown as Deal[]) {
      if (vistos.has(deal.id)) continue;
      vistos.add(deal.id);
      todos.push(deal);
    }
    if (data.length < PAGINA_DEALS) return todos;
  }

  console.error("[deals-do-funil] mais páginas do que o freio permite", MAX_PAGINAS);
  return null;
}
