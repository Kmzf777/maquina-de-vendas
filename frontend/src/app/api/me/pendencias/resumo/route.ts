import { NextResponse } from "next/server";
import { getServiceSupabase } from "@/lib/supabase/api";
import { resumoAdmin } from "@/lib/aviso-joao-servidor";
import { SEM_CACHE, falhaInterna, loginAtual, semLogin } from "@/lib/aviso-joao-rota";

export const dynamic = "force-dynamic";

/** Quanto o João já respondeu do aviso "João, leia": só administrador (S12, H31). */
export async function GET() {
  const login = await loginAtual();
  if (!login) return semLogin();
  if (!login.admin) return NextResponse.json({ error: "forbidden" }, { status: 403, headers: SEM_CACHE });
  try {
    return NextResponse.json(await resumoAdmin(await getServiceSupabase(), { agora: new Date() }), { headers: SEM_CACHE });
  } catch (err) {
    return falhaInterna("resumo", err);
  }
}
