import { NextResponse, type NextRequest } from "next/server";
import { getServiceSupabase } from "@/lib/supabase/api";
import { emLotes, lerEmPaginas, LeituraIncompletaError } from "@/lib/ler-em-paginas";

export async function GET(
  _request: NextRequest,
  { params }: { params: Promise<{ id: string }> }
) {
  try {
    const { id } = await params;
    const supabase = await getServiceSupabase();

    // Tudo em páginas e em lotes (S14): com mais de 1.000 pendentes o PostgREST devolvia só os
    // 1.000 primeiros, e quem recebeu ontem e estava além do corte não aparecia como conflito.
    // Erro em qualquer leitura vira 500: checagem pela metade não pode liberar o disparo.

    // Step 1: pending lead_ids in this broadcast (simple query, no joins)
    const pendingRows = await lerEmPaginas<{ id: string; lead_id: string }>(
      () =>
        supabase
          .from("broadcast_leads")
          .select("id, lead_id")
          .eq("broadcast_id", id)
          .eq("status", "pending")
          .order("id", { ascending: true }),
      { rotulo: "pendentes do disparo", chave: (r) => r.id },
    );
    if (!pendingRows.length) {
      return NextResponse.json({ conflicts: [] });
    }

    type LeadRow = { id: string; phone: string; name: string | null };
    const pendingLeadIds = [...new Set(pendingRows.map((r) => r.lead_id))];

    // Step 2: get phone numbers for these leads (em lotes: um `in` com todos não cabe na URL)
    const pendingLeadData: LeadRow[] = [];
    for (const lote of emLotes(pendingLeadIds)) {
      pendingLeadData.push(
        ...(await lerEmPaginas<LeadRow>(
          () => supabase.from("leads").select("id, phone, name").in("id", lote).order("id", { ascending: true }),
          { rotulo: "telefones dos pendentes", chave: (l) => l.id },
        )),
      );
    }

    const phones = [...new Set(pendingLeadData.map((l) => l.phone).filter(Boolean))] as string[];

    if (!phones.length) {
      return NextResponse.json({ conflicts: [] });
    }

    // Step 3: find ALL lead_ids that share these phones (handles duplicate lead records)
    const leadsWithPhones: LeadRow[] = [];
    for (const lote of emLotes(phones)) {
      leadsWithPhones.push(
        ...(await lerEmPaginas<LeadRow>(
          () => supabase.from("leads").select("id, phone, name").in("phone", lote).order("id", { ascending: true }),
          { rotulo: "leads com o mesmo telefone", chave: (l) => l.id },
        )),
      );
    }

    const allLeadIds = leadsWithPhones.map((l) => l.id);

    // Guard: if no lead IDs found (data issue), no conflicts possible
    if (!allLeadIds.length) {
      return NextResponse.json({ conflicts: [] });
    }

    const phoneByLeadId: Record<string, string> = {};
    const nameByPhone: Record<string, string | null> = {};
    for (const l of leadsWithPhones) {
      phoneByLeadId[l.id] = l.phone;
      if (!(l.phone in nameByPhone)) nameByPhone[l.phone] = l.name;
    }

    // Build map: phone → pending lead_id (for the conflict result)
    const phoneToLeadId: Record<string, string> = {};
    for (const l of pendingLeadData) {
      if (l.phone && !(l.phone in phoneToLeadId)) {
        phoneToLeadId[l.phone] = l.id;
      }
    }

    const cutoffIso = new Date(Date.now() - 48 * 60 * 60 * 1000).toISOString();

    // Step 4: recent sends in OTHER broadcasts for any of these lead_ids (no joins).
    // A janela de 48 h vai no servidor: antes vinha o histórico inteiro de envios (cortado em
    // 1.000) e o filtro era em memória.
    type BlRow = { id: string; lead_id: string; broadcast_id: string; sent_at: string | null };
    const withinWindow: BlRow[] = [];
    for (const lote of emLotes(allLeadIds)) {
      withinWindow.push(
        ...(await lerEmPaginas<BlRow>(
          () =>
            supabase
              .from("broadcast_leads")
              .select("id, lead_id, broadcast_id, sent_at")
              .in("lead_id", lote)
              .neq("broadcast_id", id)
              .in("status", ["sent", "delivered"])
              .gte("sent_at", cutoffIso)
              .order("id", { ascending: true }),
          { rotulo: "envios recentes", chave: (r) => r.id },
        )),
      );
    }

    if (!withinWindow.length) {
      return NextResponse.json({ conflicts: [] });
    }

    // Mais recente primeiro: o conflito mostrado por telefone é o último envio.
    withinWindow.sort((a, b) => Date.parse(b.sent_at ?? "") - Date.parse(a.sent_at ?? ""));

    // Step 5: fetch broadcast names for display (separate query)
    const conflictBroadcastIds = [...new Set(withinWindow.map((r) => r.broadcast_id))];
    const { data: broadcastNames } = await supabase
      .from("broadcasts")
      .select("id, name")
      .in("id", conflictBroadcastIds);

    const broadcastNameById: Record<string, string> = {};
    for (const b of (broadcastNames ?? []) as { id: string; name: string }[]) {
      broadcastNameById[b.id] = b.name;
    }

    // Deduplicate by phone — one conflict entry per phone
    const seenPhones = new Set<string>();
    const conflicts = [];
    for (const row of withinWindow) {
      const phone = phoneByLeadId[row.lead_id];
      if (!phone || seenPhones.has(phone)) continue;
      seenPhones.add(phone);

      conflicts.push({
        lead_id: phoneToLeadId[phone] ?? row.lead_id,
        lead_name: nameByPhone[phone] ?? null,
        lead_phone: phone,
        last_broadcast_id: row.broadcast_id,
        last_broadcast_name: broadcastNameById[row.broadcast_id] ?? "—",
        last_sent_at: row.sent_at ?? "",
      });
    }

    return NextResponse.json({ conflicts });
  } catch (err: unknown) {
    if (err instanceof LeituraIncompletaError) {
      return NextResponse.json({ error: err.message }, { status: 500 });
    }
    const message = err instanceof Error ? err.message : String(err);
    const stack = err instanceof Error ? err.stack : undefined;
    return NextResponse.json({ error: message, stack }, { status: 500 });
  }
}
