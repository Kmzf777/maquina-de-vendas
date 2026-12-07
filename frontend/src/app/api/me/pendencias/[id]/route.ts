import { NextResponse, type NextRequest } from "next/server";
import { getServiceSupabase } from "@/lib/supabase/api";
import { responder } from "@/lib/aviso-joao-servidor";
import { SEM_CACHE, falhaInterna, loginAtual, segmentoPeloBackend, semLogin } from "@/lib/aviso-joao-rota";

export const dynamic = "force-dynamic";

/** Resposta de um toque no aviso "João, leia". Corpo: `{ resposta }`. Só o dono responde. */
export async function POST(request: NextRequest, { params }: { params: Promise<{ id: string }> }) {
  const login = await loginAtual();
  if (!login) return semLogin();
  const { id } = await params;
  const body = (await request.json().catch(() => null)) as { resposta?: unknown } | null;
  if (typeof body?.resposta !== "string" || !body.resposta.trim()) {
    return NextResponse.json({ error: "Escolha uma resposta." }, { status: 400, headers: SEM_CACHE });
  }
  try {
    const r = await responder(await getServiceSupabase(), {
      id,
      userId: login.id,
      email: login.email,
      resposta: body.resposta.trim(),
      agora: new Date(),
      segmentoNoBackend: segmentoPeloBackend,
    });
    return NextResponse.json(r.corpo, { status: r.status, headers: SEM_CACHE });
  } catch (err) {
    return falhaInterna("responder", err);
  }
}
