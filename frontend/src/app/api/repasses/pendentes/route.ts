import { NextResponse } from "next/server";
import { createClient as createServerClient } from "@/lib/supabase/server";
import { getServiceSupabase } from "@/lib/supabase/api";
import { buscarRepassesPendentes } from "@/lib/repasses-pendentes";

export const dynamic = "force-dynamic";

const SEM_CACHE = { "Cache-Control": "no-store" };

/**
 * Repasses que esperam atendimento humano, para o pop-up de repasse (E24/E27).
 * Vendedor: só os dele. Admin: os de todo vendedor que atende no CRM. Só leitura.
 */
export async function GET() {
  let userId: string | undefined;
  let admin = false;
  try {
    const { data, error } = await (await createServerClient()).auth.getUser();
    if (error) throw error;
    userId = data.user?.id;
    admin = data.user?.app_metadata?.role === "admin";
  } catch {
    userId = undefined;
  }
  if (!userId) return NextResponse.json({ error: "unauthorized" }, { status: 401, headers: SEM_CACHE });

  try {
    const supabase = await getServiceSupabase();
    const corpo = await buscarRepassesPendentes(supabase, { userId, admin, agora: new Date() });
    return NextResponse.json(corpo, { headers: SEM_CACHE });
  } catch (err) {
    console.error("[repasses-pendentes] leitura falhou:", err);
    return NextResponse.json({ error: "falha ao ler repasses" }, { status: 500, headers: SEM_CACHE });
  }
}
