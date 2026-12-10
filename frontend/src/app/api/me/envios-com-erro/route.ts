import { NextResponse } from "next/server";
import { createClient as createServerClient } from "@/lib/supabase/server";
import { getServiceSupabase } from "@/lib/supabase/api";
import { buscarEnviosComErro } from "@/lib/envios-com-erro";

export const dynamic = "force-dynamic";

const SEM_CACHE = { "Cache-Control": "no-store" };

/**
 * Envios do vendedor que a Meta não entregou, para o pop-up de envio com erro (H83).
 * Vendedor: só os do número dele. Admin: de todos os números. Só leitura.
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
    const corpo = await buscarEnviosComErro(supabase, { userId, admin, agora: new Date() });
    return NextResponse.json(corpo, { headers: SEM_CACHE });
  } catch (err) {
    console.error("[envios-com-erro] leitura falhou:", err);
    return NextResponse.json({ error: "falha ao ler envios" }, { status: 500, headers: SEM_CACHE });
  }
}
