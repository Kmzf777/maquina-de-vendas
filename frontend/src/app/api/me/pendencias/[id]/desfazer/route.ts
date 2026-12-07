import { NextResponse, type NextRequest } from "next/server";
import { getServiceSupabase } from "@/lib/supabase/api";
import { desfazer } from "@/lib/aviso-joao-servidor";
import { SEM_CACHE, falhaInterna, loginAtual, semLogin } from "@/lib/aviso-joao-rota";

export const dynamic = "force-dynamic";

/** Desfaz a resposta: o dono por 10 minutos; administrador a qualquer hora (S12). */
export async function POST(_request: NextRequest, { params }: { params: Promise<{ id: string }> }) {
  const login = await loginAtual();
  if (!login) return semLogin();
  const { id } = await params;
  try {
    const r = await desfazer(await getServiceSupabase(), {
      id,
      userId: login.id,
      admin: login.admin,
      email: login.email,
      agora: new Date(),
    });
    return NextResponse.json(r.corpo, { status: r.status, headers: SEM_CACHE });
  } catch (err) {
    return falhaInterna("desfazer", err);
  }
}
