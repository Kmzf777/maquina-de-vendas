import { NextResponse, type NextRequest } from "next/server";
import { createClient as createServerClient } from "@/lib/supabase/server";
import { getServiceSupabase } from "@/lib/supabase/api";
import { SemPermissaoAlertaCiclo } from "@/lib/alerta-ciclo-leitura";
import { AvisoInvalido, criarCardDoAviso, type FunilReposicao } from "@/lib/aviso-em-atencao";

export const dynamic = "force-dynamic";
const SEM_CACHE = { "Cache-Control": "no-store" };

/**
 * Cliente do alerta sem card (S16b, H79 resposta 12): o João escolhe o funil de Reposição e o card
 * nasce direto em "Em atenção". Não manda mensagem a ninguém.
 */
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
  let corpo: { aviso_id?: unknown; funil?: unknown };
  try {
    corpo = await request.json();
  } catch {
    return NextResponse.json({ error: "corpo inválido" }, { status: 400, headers: SEM_CACHE });
  }
  if (typeof corpo?.aviso_id !== "string" || typeof corpo?.funil !== "string") {
    return NextResponse.json({ error: "aviso_id e funil" }, { status: 400, headers: SEM_CACHE });
  }
  try {
    const r = await criarCardDoAviso(await getServiceSupabase(), {
      userId, admin, avisoId: corpo.aviso_id, funil: corpo.funil as FunilReposicao, agora: new Date(),
    });
    return NextResponse.json(r, { headers: SEM_CACHE });
  } catch (err) {
    if (err instanceof SemPermissaoAlertaCiclo) return NextResponse.json({ error: "forbidden" }, { status: 403, headers: SEM_CACHE });
    if (err instanceof AvisoInvalido) return NextResponse.json({ error: err.message }, { status: 400, headers: SEM_CACHE });
    console.error("[avisos-em-atencao] card falhou:", err);
    return NextResponse.json({ error: "falha ao criar o card" }, { status: 500, headers: SEM_CACHE });
  }
}
