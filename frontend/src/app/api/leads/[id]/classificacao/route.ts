import { type NextRequest } from "next/server";
import { encaminharClassificacao } from "@/lib/leads/classificacao-proxy";

/** Estado de "lead bom" e do segmento (com origem) para o cabeçalho da conversa. */
export async function GET(_request: NextRequest, { params }: { params: Promise<{ id: string }> }) {
  const { id } = await params;
  return encaminharClassificacao(id, "classificacao");
}
