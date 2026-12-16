import { NextResponse, type NextRequest } from "next/server";
import { getServiceSupabase } from "@/lib/supabase/api";
import { emLotes, lerEmPaginas, LeituraIncompletaError } from "@/lib/ler-em-paginas";

/**
 * Trava 1 da H117 (16/12/2026), palavras do Rafael: "9 A 10 A 11 A e opção de enviar mesmo
 * assim". No máximo 1 mensagem de marketing por lead a cada 48 h.
 *
 * Quem recebeu toque automático do João (job `joao_*` enviado, menos o de mover o card) nas
 * últimas 48 h SAI do disparo. Quem garante é o worker do backend (CAMADA 2.3), lead a lead,
 * venha o disparo de onde vier. Esta rota só:
 *   GET  → mostra quem sai (pendentes ainda não liberados), com nome e último toque;
 *   POST → "enviar mesmo assim": marca `liberado_trava_48h = true` nessas linhas pendentes.
 * Erro em qualquer leitura vira 500: a tela não pode dizer que ninguém sai sem ter olhado.
 */

const JANELA_MS = 48 * 60 * 60 * 1000;

type Pendente = { id: string; lead_id: string };
type Job = { id: string; lead_id: string; sent_at: string | null; metadata: Record<string, unknown> | null };
type Lead = { id: string; phone: string; name: string | null };
export type SaiDoDisparo = {
  lead_id: string;
  nome: string | null;
  telefone: string;
  ultimo_toque_em: string;
  template: string | null;
};

type Supabase = Awaited<ReturnType<typeof getServiceSupabase>>;

async function quemSai(supabase: Supabase, broadcastId: string): Promise<{ saem: SaiDoDisparo[]; linhas: Pendente[] }> {
  const pendentes = await lerEmPaginas<Pendente>(
    () =>
      supabase
        .from("broadcast_leads")
        .select("id, lead_id")
        .eq("broadcast_id", broadcastId)
        .eq("status", "pending")
        .eq("liberado_trava_48h", false)
        .order("id", { ascending: true }),
    { rotulo: "pendentes do disparo", chave: (r) => r.id },
  );
  if (!pendentes.length) return { saem: [], linhas: [] };

  const leadIds = [...new Set(pendentes.map((p) => p.lead_id))];
  const corte = new Date(Date.now() - JANELA_MS).toISOString();

  // O último toque de cada lead (o job de mover não manda mensagem e não conta).
  const ultimo = new Map<string, Job>();
  for (const lote of emLotes(leadIds)) {
    const jobs = await lerEmPaginas<Job>(
      () =>
        supabase
          .from("follow_up_jobs")
          .select("id, lead_id, sent_at, metadata")
          .in("lead_id", lote)
          .eq("status", "sent")
          .like("job_type", "joao_%")
          .gte("sent_at", corte)
          .order("id", { ascending: true }),
      { rotulo: "toques do João nas últimas 48 h", chave: (j) => j.id },
    );
    for (const job of jobs) {
      if (job.metadata?.acao === "mover_etapa" || !job.sent_at) continue;
      const atual = ultimo.get(job.lead_id);
      if (!atual || Date.parse(job.sent_at) > Date.parse(atual.sent_at ?? "")) ultimo.set(job.lead_id, job);
    }
  }
  if (!ultimo.size) return { saem: [], linhas: [] };

  const leads = new Map<string, Lead>();
  for (const lote of emLotes([...ultimo.keys()])) {
    const linhas = await lerEmPaginas<Lead>(
      () => supabase.from("leads").select("id, phone, name").in("id", lote).order("id", { ascending: true }),
      { rotulo: "leads que saem", chave: (l) => l.id },
    );
    for (const l of linhas) leads.set(l.id, l);
  }

  const saem: SaiDoDisparo[] = [...ultimo.entries()]
    .map(([leadId, job]) => ({
      lead_id: leadId,
      nome: leads.get(leadId)?.name ?? null,
      telefone: leads.get(leadId)?.phone ?? "",
      ultimo_toque_em: job.sent_at as string,
      template: typeof job.metadata?.template_name === "string" ? (job.metadata.template_name as string) : null,
    }))
    .sort((a, b) => Date.parse(b.ultimo_toque_em) - Date.parse(a.ultimo_toque_em));

  return { saem, linhas: pendentes.filter((p) => ultimo.has(p.lead_id)) };
}

function erro(err: unknown) {
  // LeituraIncompletaError (página com erro) e qualquer outra falha: 500, nunca lista vazia.
  const message = err instanceof LeituraIncompletaError || err instanceof Error ? err.message : String(err);
  return NextResponse.json({ error: message }, { status: 500 });
}

export async function GET(_request: NextRequest, { params }: { params: Promise<{ id: string }> }) {
  try {
    const { id } = await params;
    const supabase = await getServiceSupabase();
    const { saem } = await quemSai(supabase, id);
    return NextResponse.json({ saem });
  } catch (err: unknown) {
    return erro(err);
  }
}

export async function POST(_request: NextRequest, { params }: { params: Promise<{ id: string }> }) {
  try {
    const { id } = await params;
    const supabase = await getServiceSupabase();
    const { linhas } = await quemSai(supabase, id);
    if (!linhas.length) return NextResponse.json({ liberados: 0 });

    for (const lote of emLotes(linhas.map((l) => l.id))) {
      const { error } = await supabase
        .from("broadcast_leads")
        .update({ liberado_trava_48h: true })
        .eq("broadcast_id", id)
        .eq("status", "pending")
        .in("id", lote);
      if (error) return NextResponse.json({ error: error.message }, { status: 500 });
    }
    return NextResponse.json({ liberados: new Set(linhas.map((l) => l.lead_id)).size });
  } catch (err: unknown) {
    return erro(err);
  }
}
