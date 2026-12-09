import { NextResponse, type NextRequest } from "next/server";
import { createClient as createServerClient } from "@/lib/supabase/server";
import { getServiceSupabase } from "@/lib/supabase/api";
import { SemPermissaoAlertaCiclo } from "@/lib/alerta-ciclo-leitura";
import { AvisoInvalido, marcarAvisosVistos } from "@/lib/aviso-em-atencao";

export const dynamic = "force-dynamic";
const SEM_CACHE = { "Cache-Control": "no-store" };

/** "Vi" no pop-up "Em atenção" (S16b, H79): marca os avisos como vistos por quem clicou. */
export async function POST(request: NextRequest) {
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
  let corpo: { ids?: unknown };
  try {
    corpo = await request.json();
  } catch {
    return NextResponse.json({ error: "corpo inválido" }, { status: 400, headers: SEM_CACHE });
  }
  try {
    await marcarAvisosVistos(await getServiceSupabase(), { userId, admin, ids: corpo?.ids, agora: new Date() });
    return NextResponse.json({ ok: true }, { headers: SEM_CACHE });
  } catch (err) {
    if (err instanceof SemPermissaoAlertaCiclo) return NextResponse.json({ error: "forbidden" }, { status: 403, headers: SEM_CACHE });
    if (err instanceof AvisoInvalido) return NextResponse.json({ error: err.message }, { status: 400, headers: SEM_CACHE });
    console.error("[avisos-em-atencao] visto falhou:", err);
    return NextResponse.json({ error: "falha ao gravar" }, { status: 500, headers: SEM_CACHE });
  }
}
