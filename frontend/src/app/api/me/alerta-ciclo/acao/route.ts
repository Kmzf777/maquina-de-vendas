import { NextResponse, type NextRequest } from "next/server";
import { createClient as createServerClient } from "@/lib/supabase/server";
import { getServiceSupabase } from "@/lib/supabase/api";
import { SemPermissaoAlertaCiclo } from "@/lib/alerta-ciclo-leitura";
import { AcaoInvalida, registrarAcaoDoAlerta } from "@/lib/alerta-ciclo-acao";

export const dynamic = "force-dynamic";

const SEM_CACHE = { "Cache-Control": "no-store" };

/**
 * Botões do alerta de ciclo (H64): grava "falei com ele", "adiar até" ou "perdido" em
 * `lead_events`. Admin ou vendedor que atende no CRM. Não manda mensagem a ninguém.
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

  let corpo: unknown;
  try {
    corpo = await request.json();
  } catch {
    return NextResponse.json({ error: "corpo inválido" }, { status: 400, headers: SEM_CACHE });
  }

  try {
    const supabase = await getServiceSupabase();
    await registrarAcaoDoAlerta(supabase, { userId, admin, corpo, agora: new Date() });
    return NextResponse.json({ ok: true }, { headers: SEM_CACHE });
  } catch (err) {
    if (err instanceof SemPermissaoAlertaCiclo) {
      return NextResponse.json({ error: "forbidden" }, { status: 403, headers: SEM_CACHE });
    }
    if (err instanceof AcaoInvalida) {
      return NextResponse.json({ error: err.message }, { status: 400, headers: SEM_CACHE });
    }
    console.error("[alerta-ciclo] ação falhou:", err);
    return NextResponse.json({ error: "falha ao gravar" }, { status: 500, headers: SEM_CACHE });
  }
}
