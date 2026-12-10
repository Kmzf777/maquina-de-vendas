/**
 * Pedaços comuns das rotas `/api/me/pendencias/*` (aviso "João, leia", S12): quem é o login
 * e como a troca de segmento chega ao serviço da S5. Só servidor.
 */
import { NextResponse } from "next/server";
import { createClient } from "@/lib/supabase/server";
import { backendUrl } from "@/lib/quotes/backend";
import type { SegmentoNoBackend } from "@/lib/aviso-joao-servidor";

export const SEM_CACHE = { "Cache-Control": "no-store" };

export interface Login {
  id: string;
  email: string;
  admin: boolean;
}

export async function loginAtual(): Promise<Login | null> {
  try {
    const { data, error } = await (await createClient()).auth.getUser();
    if (error || !data.user) return null;
    return {
      id: data.user.id,
      // `by` do serviço de segmento: o e-mail do login, nunca o que o navegador mandar.
      email: data.user.email ?? data.user.id,
      admin: data.user.app_metadata?.role === "admin",
    };
  } catch {
    return null;
  }
}

export function semLogin(): NextResponse {
  return NextResponse.json({ error: "unauthorized" }, { status: 401, headers: SEM_CACHE });
}

export function falhaInterna(onde: string, err: unknown): NextResponse {
  console.error(`[aviso-joao] ${onde}:`, err);
  return NextResponse.json({ error: "Falha ao ler as pendências." }, { status: 500, headers: SEM_CACHE });
}

/** Mesmo caminho do seletor de segmento da conversa (`/api/leads/[id]/segmento`). */
export const segmentoPeloBackend: SegmentoNoBackend = async (leadId, segmento, por) => {
  try {
    const r = await fetch(`${backendUrl()}/api/leads/${encodeURIComponent(leadId)}/segmento`, {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify({ segmento, by: por }),
      cache: "no-store",
    });
    if (r.ok) return { ok: true };
    const corpo = (await r.json().catch(() => ({}))) as { detail?: unknown };
    return { ok: false, erro: `segmento: ${r.status} ${JSON.stringify(corpo.detail ?? "")}` };
  } catch (err) {
    return { ok: false, erro: `segmento: ${String(err)}` };
  }
};
