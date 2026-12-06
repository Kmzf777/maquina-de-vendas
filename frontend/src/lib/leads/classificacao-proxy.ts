/**
 * Proxy das rotas de classificação do lead (S5, 05/12/2026): "lead bom" e segmento manual.
 *
 * O FastAPI não confere login (rede interna). Quem confere é esta camada: exige sessão e manda
 * em `by` o e-mail de quem clicou — sempre o do login, nunca o que o navegador enviar.
 * Vendedor e administrador podem (no CRM, quem não é admin é vendedor: `use-current-role`).
 */
import { NextResponse } from "next/server";
import { createClient } from "@/lib/supabase/server";
import { backendUrl } from "@/lib/quotes/backend";

type Caminho = "classificacao" | "lead-bom" | "segmento";

export async function encaminharClassificacao(
  leadId: string,
  caminho: Caminho,
  corpo?: Record<string, unknown>,
): Promise<NextResponse> {
  const supabase = await createClient();
  const {
    data: { user },
    error,
  } = await supabase.auth.getUser();
  if (error || !user) return NextResponse.json({ error: "Não autenticado" }, { status: 401 });

  let upstream: Response;
  try {
    upstream = await fetch(`${backendUrl()}/api/leads/${encodeURIComponent(leadId)}/${caminho}`, {
      method: corpo ? "POST" : "GET",
      headers: { "Content-Type": "application/json" },
      body: corpo ? JSON.stringify({ ...corpo, by: user.email ?? user.id }) : undefined,
      cache: "no-store",
    });
  } catch {
    return NextResponse.json({ error: "Falha ao conectar ao backend" }, { status: 502 });
  }
  const dados = await upstream.json().catch(() => ({}));
  return NextResponse.json(dados, { status: upstream.status });
}
