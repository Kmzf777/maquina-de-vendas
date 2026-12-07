import { NextResponse } from "next/server";
import { createClient as createServerClient } from "@/lib/supabase/server";
import { getServiceSupabase } from "@/lib/supabase/api";
import { buscarAlertasDeCiclo, SemPermissaoAlertaCiclo } from "@/lib/alerta-ciclo-leitura";

export const dynamic = "force-dynamic";

const SEM_CACHE = { "Cache-Control": "no-store" };

/**
 * Alerta de ciclo (decisões 34, A4 e H50): clientes recorrentes, de private label e da Praça da
 * Moça que passaram do ciclo de recompra. Admin ou vendedor que atende no CRM. Só leitura.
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
    const corpo = await buscarAlertasDeCiclo(supabase, { userId, admin, agora: new Date() });
    return NextResponse.json(corpo, { headers: SEM_CACHE });
  } catch (err) {
    if (err instanceof SemPermissaoAlertaCiclo) {
      return NextResponse.json({ error: "forbidden" }, { status: 403, headers: SEM_CACHE });
    }
    console.error("[alerta-ciclo] leitura falhou:", err);
    return NextResponse.json({ error: "falha ao ler o alerta de ciclo" }, { status: 500, headers: SEM_CACHE });
  }
}
