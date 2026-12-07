import { NextResponse, type NextRequest } from "next/server";
import { createClient as createServerClient } from "@/lib/supabase/server";
import { getServiceSupabase } from "@/lib/supabase/api";
import { buscarPesquisas, diasDoPeriodo } from "@/lib/pesquisas-leitura";

export const dynamic = "force-dynamic";

const SEM_CACHE = { "Cache-Control": "no-store" };

/**
 * Painel das pesquisas (S17): perda, NPS e kit. Vendedor vê só as dele; admin vê todas.
 * `?dias=30|90|180` (outro valor vira 90). Só leitura.
 */
export async function GET(request: NextRequest) {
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
    const dias = diasDoPeriodo(request.nextUrl.searchParams.get("dias"));
    const corpo = await buscarPesquisas(supabase, { userId, admin, dias, agora: new Date() });
    return NextResponse.json(corpo, { headers: SEM_CACHE });
  } catch (err) {
    console.error("[pesquisas] leitura falhou:", err);
    return NextResponse.json({ error: "falha ao ler as pesquisas" }, { status: 500, headers: SEM_CACHE });
  }
}
