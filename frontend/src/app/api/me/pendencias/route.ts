import { NextResponse } from "next/server";
import { getServiceSupabase } from "@/lib/supabase/api";
import { lerFila } from "@/lib/aviso-joao-servidor";
import { SEM_CACHE, falhaInterna, loginAtual, semLogin } from "@/lib/aviso-joao-rota";

export const dynamic = "force-dynamic";

/** Fila do aviso "João, leia" do próprio login: quanto falta e as próximas perguntas (S12). */
export async function GET() {
  const login = await loginAtual();
  if (!login) return semLogin();
  try {
    const corpo = await lerFila(await getServiceSupabase(), { userId: login.id, agora: new Date() });
    return NextResponse.json(corpo, { headers: SEM_CACHE });
  } catch (err) {
    return falhaInterna("fila", err);
  }
}
