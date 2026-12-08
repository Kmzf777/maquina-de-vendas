// frontend/src/app/api/quick-replies/[id]/route.ts
import { NextResponse, type NextRequest } from "next/server";
import { getServiceSupabase } from "@/lib/supabase/api";
import { exigirQuemPodeEditar, lerRespostaRapida } from "@/lib/quick-replies-acesso";

const NAO_ACHADA = { error: "Resposta rápida não encontrada." };

/** Editar: João e administradores (N16, J5, H2). */
export async function PUT(request: NextRequest, { params }: { params: Promise<{ id: string }> }) {
  const barrado = await exigirQuemPodeEditar();
  if (barrado) return barrado;

  const { id } = await params;
  const lida = await lerRespostaRapida(request);
  if (!lida.ok) return NextResponse.json({ error: lida.erro }, { status: 400 });

  const supabase = await getServiceSupabase();
  const { data, error } = await supabase
    .from("quick_replies")
    .update({ ...lida.campos, updated_at: new Date().toISOString() })
    .eq("id", id)
    .select()
    .maybeSingle();

  if (error) return NextResponse.json({ error: "Não consegui salvar a resposta rápida." }, { status: 500 });
  if (!data) return NextResponse.json(NAO_ACHADA, { status: 404 });
  return NextResponse.json(data);
}

/** Apagar: João e administradores (N16, J5, H2). A tela pede confirmação antes. */
export async function DELETE(_request: NextRequest, { params }: { params: Promise<{ id: string }> }) {
  const barrado = await exigirQuemPodeEditar();
  if (barrado) return barrado;

  const { id } = await params;
  const supabase = await getServiceSupabase();
  const { data, error } = await supabase.from("quick_replies").delete().eq("id", id).select("id");

  if (error) return NextResponse.json({ error: "Não consegui apagar a resposta rápida." }, { status: 500 });
  if (!data || data.length === 0) return NextResponse.json(NAO_ACHADA, { status: 404 });
  return NextResponse.json({ ok: true });
}
