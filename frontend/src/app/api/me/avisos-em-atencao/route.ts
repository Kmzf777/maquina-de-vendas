import { NextResponse } from "next/server";
import { createClient as createServerClient } from "@/lib/supabase/server";
import { getServiceSupabase } from "@/lib/supabase/api";
import { SemPermissaoAlertaCiclo } from "@/lib/alerta-ciclo-leitura";
import { buscarAvisosEmAtencao } from "@/lib/aviso-em-atencao";

export const dynamic = "force-dynamic";
const SEM_CACHE = { "Cache-Control": "no-store" };

/** Pop-up "Em atenção" (S16b, H79): os avisos que quem está logado ainda não viu. */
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
    const corpo = await buscarAvisosEmAtencao(await getServiceSupabase(), { userId, admin });
    // H124: quem está logado, para o pop-up decidir o som (admin vê calado, E27).
    return NextResponse.json({ ...corpo, papel: admin ? "admin" : "vendedor", user_id: userId }, { headers: SEM_CACHE });
  } catch (err) {
    if (err instanceof SemPermissaoAlertaCiclo) return NextResponse.json({ itens: [] }, { headers: SEM_CACHE });
    console.error("[avisos-em-atencao] leitura falhou:", err);
    return NextResponse.json({ error: "falha ao ler" }, { status: 500, headers: SEM_CACHE });
  }
}
