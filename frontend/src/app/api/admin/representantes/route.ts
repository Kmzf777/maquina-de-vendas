import { NextResponse } from "next/server";
import { requireAdmin } from "@/lib/admin-auth";
import { getServiceSupabase } from "@/lib/supabase/api";

// Teto de segurança da listagem; a tabela cresce devagar (um formulário do site).
const LIMITE = 5000;

/** Cadastros do formulário de representantes, mais novos primeiro. Só admin. */
export async function GET() {
  const gate = await requireAdmin();
  if (!gate.ok) return NextResponse.json({ error: gate.error }, { status: gate.status });

  const supabase = await getServiceSupabase();
  const { data, error } = await supabase
    .from("representantes")
    .select("*")
    .order("criado_em", { ascending: false })
    .limit(LIMITE);

  if (error) return NextResponse.json({ error: error.message }, { status: 500 });
  return NextResponse.json(data ?? []);
}
