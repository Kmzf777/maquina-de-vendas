// frontend/src/app/api/quick-replies/route.ts
import { NextResponse, type NextRequest } from "next/server";
import { getServiceSupabase } from "@/lib/supabase/api";
import { exigirQuemPodeEditar, lerRespostaRapida } from "@/lib/quick-replies-acesso";

/** Lista de respostas rápidas: qualquer login com papel (admin ou vendedor) lê. */
export async function GET() {
  const barrado = await exigirQuemPodeEditar();
  if (barrado) return barrado;

  const supabase = await getServiceSupabase();
  const { data, error } = await supabase
    .from("quick_replies")
    .select("*")
    .order("title", { ascending: true });

  if (error) return NextResponse.json({ error: "Não consegui ler as respostas rápidas." }, { status: 500 });
  return NextResponse.json(data);
}

/** Criar: João e administradores (N16, J5, H2). */
export async function POST(request: NextRequest) {
  const barrado = await exigirQuemPodeEditar();
  if (barrado) return barrado;

  const lida = await lerRespostaRapida(request);
  if (!lida.ok) return NextResponse.json({ error: lida.erro }, { status: 400 });

  const supabase = await getServiceSupabase();
  const { data, error } = await supabase.from("quick_replies").insert(lida.campos).select().single();
  if (error) return NextResponse.json({ error: "Não consegui criar a resposta rápida." }, { status: 500 });
  return NextResponse.json(data, { status: 201 });
}
