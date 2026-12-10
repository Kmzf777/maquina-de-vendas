import { NextResponse, type NextRequest } from "next/server";
import { getServiceSupabase } from "@/lib/supabase/api";
import { lerSessao } from "@/lib/sessao-papel";
import { buscarCardsAbertos, ehUuid, vendedorDaAcao } from "@/lib/fila-do-dia-acao";

export const dynamic = "force-dynamic";

const SEM_CACHE = { "Cache-Control": "no-store" };
const responder = (corpo: unknown, status: number) => NextResponse.json(corpo, { status, headers: SEM_CACHE });

/**
 * Cards abertos do lead nos funis do vendedor, com a etapa de Perdido de cada funil: o que o
 * botão "Encerrar" da fila do dia leva a Perdido (pela rota de cards de sempre). Só leitura.
 */
export async function GET(request: NextRequest) {
  const sessao = await lerSessao();
  if (!sessao) return responder({ error: "unauthorized" }, 401);

  const leadId = request.nextUrl.searchParams.get("lead_id");
  if (!ehUuid(leadId)) return responder({ error: "Lead inválido." }, 400);

  const dono = vendedorDaAcao({
    userId: sessao.userId, admin: sessao.papel === "admin", pedido: request.nextUrl.searchParams.get("vendedor"),
  });
  if (!dono.ok) return responder({ error: "Sem acesso a este item." }, dono.status);

  try {
    const cards = await buscarCardsAbertos(await getServiceSupabase(), { leadId, vendedorId: dono.vendedorId });
    return responder({ cards }, 200);
  } catch (err) {
    console.error("[fila-do-dia/cards] leitura falhou:", err);
    return responder({ error: "Não consegui ler os cards agora." }, 500);
  }
}
