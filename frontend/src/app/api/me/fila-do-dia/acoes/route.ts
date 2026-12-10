import { NextResponse, type NextRequest } from "next/server";
import { getServiceSupabase } from "@/lib/supabase/api";
import { lerSessao } from "@/lib/sessao-papel";
import { janelaDoVendedor, validarAcao, vendedorDaAcao } from "@/lib/fila-do-dia-acao";

export const dynamic = "force-dynamic";

const SEM_CACHE = { "Cache-Control": "no-store" };
const responder = (corpo: unknown, status: number) => NextResponse.json(corpo, { status, headers: SEM_CACHE });

/**
 * Fila do dia, fatia 2 (H2): grava "Adiar", "Liguei e não atendeu" e "Encerrar".
 * Vendedor: só na própria fila (N53). Admin: em nome do vendedor do item (`vendedor_id`).
 * "Encerrar" só registra; os cards vão a Perdido pela rota de cards, chamada antes pelo navegador.
 */
export async function POST(request: NextRequest) {
  const sessao = await lerSessao();
  if (!sessao) return responder({ error: "unauthorized" }, 401);

  let corpo: Record<string, unknown>;
  try {
    corpo = (await request.json()) as Record<string, unknown>;
  } catch {
    return responder({ error: "Pedido inválido." }, 400);
  }

  const dono = vendedorDaAcao({ userId: sessao.userId, admin: sessao.papel === "admin", pedido: corpo?.vendedor_id });
  if (!dono.ok) {
    return responder(
      { error: dono.status === 403 ? "Este item é da fila de outro vendedor." : "Diga de qual vendedor é o item." },
      dono.status,
    );
  }

  try {
    const supabase = await getServiceSupabase();
    const janela = await janelaDoVendedor(supabase, dono.vendedorId);
    const validado = validarAcao(corpo, { agora: new Date(), janela });
    if (!validado.ok) return responder({ error: validado.erro }, 400);

    const { data, error } = await supabase
      .from("fila_do_dia_acoes")
      .insert({ ...validado.linha, vendedor_id: dono.vendedorId, feito_por: sessao.userId })
      .select("id, tipo, retornar_em")
      .single();
    if (error) throw new Error(error.message);
    return responder(data, 201);
  } catch (err) {
    console.error("[fila-do-dia/acoes] gravação falhou:", err);
    return responder({ error: "Não consegui gravar agora. Tente de novo." }, 500);
  }
}
