import { NextResponse, type NextRequest } from "next/server";
import { encaminharClassificacao } from "@/lib/leads/classificacao-proxy";

/** Troca manual do segmento (soberana sobre a automática). Corpo: `{ segmento: string }`. */
export async function POST(request: NextRequest, { params }: { params: Promise<{ id: string }> }) {
  const { id } = await params;
  const body = (await request.json().catch(() => null)) as { segmento?: unknown } | null;
  if (typeof body?.segmento !== "string" || !body.segmento.trim()) {
    return NextResponse.json({ error: "Informe o segmento" }, { status: 400 });
  }
  return encaminharClassificacao(id, "segmento", { segmento: body.segmento });
}
