import { NextResponse, type NextRequest } from "next/server";
import { createClient as createServerClient } from "@/lib/supabase/server";
import { getServiceSupabase } from "@/lib/supabase/api";
import { buscarFilaDoDia } from "@/lib/fila-do-dia-leitura";

export const dynamic = "force-dynamic";

const SEM_CACHE = { "Cache-Control": "no-store" };

/**
 * Fila do dia (decisões 28, 30, N53). Vendedor: só a própria, peça o que pedir.
 * Admin: a de todos ou, com `?vendedor=<id>`, a de um vendedor. Só leitura.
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
    const pedido = request.nextUrl.searchParams.get("vendedor");
    const corpo = await buscarFilaDoDia(supabase, { userId, admin, pedido, agora: new Date() });
    return NextResponse.json(corpo, { headers: SEM_CACHE });
  } catch (err) {
    console.error("[fila-do-dia] leitura falhou:", err);
    return NextResponse.json({ error: "falha ao ler a fila" }, { status: 500, headers: SEM_CACHE });
  }
}
