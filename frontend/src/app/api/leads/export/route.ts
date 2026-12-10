import { NextResponse } from "next/server";
import { getServiceSupabase } from "@/lib/supabase/api";
import { lerEmPaginas, LeituraIncompletaError } from "@/lib/ler-em-paginas";

export async function GET() {
  const supabase = await getServiceSupabase();

  // Em páginas (S14): com um pedido só o CSV saía com 1.000 dos ~7 mil leads, sem aviso.
  // eslint-disable-next-line @typescript-eslint/no-explicit-any
  let leads: any[];
  try {
    leads = await lerEmPaginas(
      () => supabase.from("leads").select("*").order("id", { ascending: true }),
      { rotulo: "exportação de leads", chave: (l: { id: string }) => l.id },
    );
  } catch (err) {
    if (!(err instanceof LeituraIncompletaError)) throw err;
    return NextResponse.json({ error: err.message }, { status: 500 });
  }
  // Ordem de antes: mais novo primeiro.
  leads.sort((a, b) => Date.parse(b.created_at) - Date.parse(a.created_at));

  const headers = [
    "nome", "telefone", "email", "instagram", "empresa", "cnpj",
    "razao_social", "nome_fantasia", "endereco", "telefone_comercial",
    "stage", "canal", "criado_em",
  ];

  const rows = leads.map((l) => [
    l.name || "",
    l.phone,
    l.email || "",
    l.instagram || "",
    l.company || "",
    l.cnpj || "",
    l.razao_social || "",
    l.nome_fantasia || "",
    l.endereco || "",
    l.telefone_comercial || "",
    l.stage,
    l.channel,
    l.created_at,
  ]);

  const csvContent = [
    headers.join(","),
    ...rows.map((r) =>
      r.map((v) => `"${String(v).replace(/"/g, '""')}"`).join(",")
    ),
  ].join("\n");

  return new NextResponse(csvContent, {
    headers: {
      "Content-Type": "text/csv; charset=utf-8",
      "Content-Disposition": `attachment; filename="leads-${new Date().toISOString().slice(0, 10)}.csv"`,
    },
  });
}
