import { NextResponse, type NextRequest } from "next/server";
import { getServiceSupabase } from "@/lib/supabase/api";
import { APP_ENV } from "@/lib/env";
import { lerEmPaginas, LeituraIncompletaError } from "@/lib/ler-em-paginas";

export async function GET(request: NextRequest) {
  const supabase = await getServiceSupabase();
  const period = request.nextUrl.searchParams.get("period") || "30d";

  const daysMap: Record<string, number> = { "7d": 7, "30d": 30, "90d": 90 };
  const days = daysMap[period] || 30;
  const since = new Date(Date.now() - days * 24 * 60 * 60 * 1000).toISOString();

  // S14: nada aqui pode depender de uma resposta só (o PostgREST corta em 1.000 linhas).
  // O que é só um número sai por contagem exata no servidor; o que alimenta a série diária é
  // lido em páginas. Erro em qualquer leitura vira 500, não painel com número pela metade.
  type Msg = { id: string; created_at: string };
  type Envio = { id: string; sent_at: string | null; first_replied_at: string | null; status: string };
  let activeCadences: number;
  let activeCount: number;
  let msgs: Msg[];
  let bLeads: Envio[];
  try {
    const [activeCampaigns, enrollments, recentMessages, broadcastLeads] = await Promise.all([
      supabase
        .from("campaigns")
        .select("id", { count: "exact", head: true })
        .eq("status", "active")
        .eq("env_tag", APP_ENV),
      supabase
        .from("campaign_enrollments")
        .select("id", { count: "exact", head: true })
        .eq("status", "active")
        .eq("env_tag", APP_ENV),
      lerEmPaginas<Msg>(
        () =>
          supabase
            .from("messages")
            .select("id, created_at")
            .eq("sent_by", "cadence")
            .gte("created_at", since)
            .order("created_at", { ascending: true })
            .order("id", { ascending: true }),
        { rotulo: "mensagens de cadência", chave: (m) => m.id },
      ),
      lerEmPaginas<Envio>(
        () =>
          supabase
            .from("broadcast_leads")
            .select("id, sent_at, first_replied_at, status")
            .gte("sent_at", since)
            .order("id", { ascending: true }),
        { rotulo: "envios de disparo", chave: (l) => l.id },
      ),
    ]);
    if (activeCampaigns.error) throw new LeituraIncompletaError("campanhas ativas", activeCampaigns.error.message);
    if (enrollments.error) throw new LeituraIncompletaError("inscrições ativas", enrollments.error.message);
    activeCadences = activeCampaigns.count ?? 0;
    activeCount = enrollments.count ?? 0;
    msgs = recentMessages;
    bLeads = broadcastLeads;
  } catch (err) {
    if (!(err instanceof LeituraIncompletaError)) throw err;
    return NextResponse.json({ error: err.message }, { status: 500 });
  }

  const disparosFeitos = bLeads.filter((l) => l.status === "sent" || l.status === "delivered").length;
  const respondedCount = bLeads.filter((l) => l.first_replied_at !== null).length;
  const totalSent = disparosFeitos;
  const responseRate = totalSent > 0 ? Math.round((respondedCount / totalSent) * 100) : 0;

  // Build daily trend data
  const dailyMap: Record<string, { sent: number; responded: number }> = {};

  for (const m of msgs) {
    const day = m.created_at.slice(0, 10);
    if (!dailyMap[day]) dailyMap[day] = { sent: 0, responded: 0 };
    dailyMap[day].sent++;
  }

  for (const l of bLeads) {
    if (l.first_replied_at) {
      const day = l.first_replied_at.slice(0, 10);
      if (day >= since.slice(0, 10)) {
        if (!dailyMap[day]) dailyMap[day] = { sent: 0, responded: 0 };
        dailyMap[day].responded++;
      }
    }
  }

  const trend = Object.entries(dailyMap)
    .sort(([a], [b]) => a.localeCompare(b))
    .map(([date, data]) => ({ date, ...data }));

  return NextResponse.json({
    disparosFeitos,
    activeCadences,
    leadsInFollowUp: activeCount,
    responseRate,
    respondedCount,
    trend,
  });
}
