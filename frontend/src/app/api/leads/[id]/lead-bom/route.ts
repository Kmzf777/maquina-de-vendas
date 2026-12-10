import { NextResponse, type NextRequest } from "next/server";
import { encaminharClassificacao } from "@/lib/leads/classificacao-proxy";

/** Marca ou desmarca "lead bom". Corpo: `{ marcado: boolean }`. */
export async function POST(request: NextRequest, { params }: { params: Promise<{ id: string }> }) {
  const { id } = await params;
  const body = (await request.json().catch(() => null)) as { marcado?: unknown } | null;
  if (typeof body?.marcado !== "boolean") {
    return NextResponse.json({ error: "Informe `marcado` (true ou false)" }, { status: 400 });
  }
  return encaminharClassificacao(id, "lead-bom", { marcado: body.marcado });
}
