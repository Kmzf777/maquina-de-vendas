import { NextResponse, type NextRequest } from "next/server";
import { getServiceSupabase } from "@/lib/supabase/api";
import { blockedLeadIds } from "@/lib/supabase/lead-blocked";
import { emLotes, lerEmPaginas, LeituraIncompletaError } from "@/lib/ler-em-paginas";

/** Destinatários por insert. 500 linhas de dois uuids cabem folgado num pedido. */
const LOTE_DE_GRAVACAO = 500;

export async function GET(
  _request: NextRequest,
  { params }: { params: Promise<{ id: string }> }
) {
  const { id } = await params;
  const supabase = await getServiceSupabase();
  // Em páginas: disparo com mais de 1.000 destinatários vinha cortado (teto do PostgREST).
  type Destinatario = { id: string; sent_at: string | null } & Record<string, unknown>;
  let data: Destinatario[];
  try {
    data = await lerEmPaginas<Destinatario>(
      () =>
        supabase
          .from("broadcast_leads")
          .select("*, leads(id, name, phone, company)")
          .eq("broadcast_id", id)
          .order("id", { ascending: true }),
      { rotulo: "destinatários do disparo", chave: (l) => l.id },
    );
  } catch (err) {
    if (!(err instanceof LeituraIncompletaError)) throw err;
    return NextResponse.json({ error: err.message }, { status: 500 });
  }

  // Ordem da tela (a de antes): não enviados primeiro, depois os enviados mais recentes.
  const instante = (l: Destinatario) => (l.sent_at ? Date.parse(l.sent_at) : Number.POSITIVE_INFINITY);
  data.sort((a, b) => instante(b) - instante(a) || (a.id < b.id ? -1 : a.id > b.id ? 1 : 0));
  return NextResponse.json(data);
}

export async function POST(
  request: NextRequest,
  { params }: { params: Promise<{ id: string }> }
) {
  const { id } = await params;
  const body = await request.json();
  const supabase = await getServiceSupabase();

  // Sem repetição: o mesmo id duas vezes no pedido é um destinatário só.
  const leadIds: string[] = [...new Set<string>((body.lead_ids || []).filter(Boolean))];

  // CAMADA 1 — filtro de origem, espelhando `assign_leads` em
  // `backend/app/broadcast/router.py:121`. O CRM insere em `broadcast_leads` com
  // service-role por ESTA rota (quick-send-modal, create-broadcast-modal e
  // broadcast-detail), sem passar pelo FastAPI — sem o filtro aqui, a camada 1 inteira
  // do broadcast é contornada e quem pediu para sair volta para a fila de disparo.
  // Filtro SILENCIOSO, não erro: o disparo prossegue com os demais leads. O contador
  // volta na resposta para a UI poder avisar quantos ficaram de fora.
  const bloqueados = await blockedLeadIds(supabase, leadIds);
  const liberados = leadIds.filter((leadId) => !bloqueados.has(leadId));
  const skipped_blacklist = leadIds.length - liberados.length;

  // Gravação em lotes (S14). Antes era um insert por lead com o erro ignorado: milhares de
  // idas ao banco num público grande e falha parcial calada. `ignoreDuplicates` mantém o
  // comportamento de antes para quem já estava no disparo (UNIQUE broadcast_id, lead_id): não
  // entra de novo e não conta. Qualquer outro erro para a gravação e vira 500 com a conta.
  let assigned = 0;
  let falha: string | null = null;
  for (const lote of emLotes(liberados, LOTE_DE_GRAVACAO)) {
    const { data, error } = await supabase
      .from("broadcast_leads")
      .upsert(
        lote.map((leadId) => ({ broadcast_id: id, lead_id: leadId })),
        { onConflict: "broadcast_id,lead_id", ignoreDuplicates: true },
      )
      .select("id");
    if (error) {
      falha = error.message;
      break;
    }
    assigned += data?.length ?? 0;
  }

  // O total do disparo é sempre o que está gravado, inclusive quando um lote falhou.
  const { count } = await supabase
    .from("broadcast_leads")
    .select("id", { count: "exact", head: true })
    .eq("broadcast_id", id);

  await supabase
    .from("broadcasts")
    .update({ total_leads: count || 0 })
    .eq("id", id);

  if (falha) {
    const n = (v: number) => v.toLocaleString("pt-BR");
    return NextResponse.json(
      {
        error: `Gravei ${n(assigned)} de ${n(liberados.length)} destinatários e parei: ${falha}. O disparo ficou incompleto; confira antes de iniciar.`,
        assigned,
        skipped_blacklist,
      },
      { status: 500 },
    );
  }

  // `skipped_blacklist` tem o mesmo nome e formato do contrato do FastAPI
  // (`backend/app/broadcast/router.py:147`), para a UI tratar as duas origens igual.
  return NextResponse.json({ assigned, skipped_blacklist });
}
