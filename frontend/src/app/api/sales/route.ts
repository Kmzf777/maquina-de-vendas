import { NextResponse, type NextRequest } from "next/server";
import { getServiceSupabase } from "@/lib/supabase/api";
import { resolverEscopoDeVendas } from "@/lib/sales/sales-scope-route";
import { limitesDoDiaBRT, padraoVendedor } from "@/lib/sales/receita";
import { resolverTipoDaVendaManual } from "@/lib/sales/tipo-venda";

/** Banco sem a migração 20261205_s3a: a coluna `tipo` (ou `tipo_fonte`) ainda não existe. */
function faltaColunaDoTipo(error: { code?: string; message?: string } | null): boolean {
  if (!error) return false;
  const msg = String(error.message ?? "");
  return (error.code === "PGRST204" || error.code === "42703") && /\btipo(_fonte)?\b/.test(msg);
}

export async function GET(request: NextRequest) {
  const { searchParams } = new URL(request.url);
  const leadId = searchParams.get("lead_id");
  const soldBy = searchParams.get("sold_by");
  const from = searchParams.get("from");
  const to = searchParams.get("to");
  const search = searchParams.get("search");
  const page = Math.max(1, parseInt(searchParams.get("page") ?? "1", 10) || 1);
  const limit = Math.min(100, Math.max(1, parseInt(searchParams.get("limit") ?? "25", 10) || 25));
  const offset = (page - 1) * limit;

  const supabase = await getServiceSupabase();

  const escopoRes = await resolverEscopoDeVendas();
  if (!escopoRes.ok) return escopoRes.resposta;
  const escopo = escopoRes.escopo;

  let query = supabase
    .from("sales")
    // `sale_items` embutido: a edição de venda (SaleCreateModal + BlingOrderForm)
    // reabre o formulário com esses itens quando a venda tem pedido no Bling — sem
    // eles o PUT em /pedidos/vendas/{id} substituiria os itens do pedido no ERP
    // pelo que estivesse (vazio) no formulário. Ordenado por `ordem`, a ordem do
    // pedido original.
    .select(
      "*, leads(id, name, phone, company), deals(id, title), sale_items(*)",
      { count: "exact" }
    )
    .order("sold_at", { ascending: false })
    .order("ordem", { foreignTable: "sale_items", ascending: true })
    .range(offset, offset + limit - 1);

  if (leadId) query = query.eq("lead_id", leadId);
  if (soldBy) {
    // Sem diferenciar caixa, como os cards (metrics/route.ts).
    const padrao = padraoVendedor(soldBy);
    query = padrao === null ? query.eq("sold_by", soldBy) : query.ilike("sold_by", padrao);
  }
  // D7 (1e6381fe): o dia do filtro e o dia de Brasilia, igual aos cards.
  const { gte, lte } = limitesDoDiaBRT(from, to);
  if (gte) query = query.gte("sold_at", gte);
  if (lte) query = query.lte("sold_at", lte);
  if (search) query = query.ilike("product", `%${search}%`);

  // O escopo entra como um parametro `or` proprio, que o PostgREST combina com
  // os filtros da URL usando AND. Por isso o `sold_by` da query string so pode
  // RESTRINGIR o conjunto ja permitido — nunca alarga-lo. A posicao desta linha
  // e irrelevante para a semantica; o que garante isso e o AND, nao a ordem.
  if (escopo) query = query.or(escopo);

  const { data, error, count } = await query;
  if (error) return NextResponse.json({ error: error.message }, { status: 500 });
  return NextResponse.json({ data: data ?? [], count: count ?? 0 });
}

export async function POST(request: NextRequest) {
  const body = await request.json();
  const supabase = await getServiceSupabase();

  if (!body.lead_id) return NextResponse.json({ error: "lead_id é obrigatório" }, { status: 400 });
  if (!body.product?.trim()) return NextResponse.json({ error: "product é obrigatório" }, { status: 400 });
  if (body.value == null || isNaN(Number(body.value))) {
    return NextResponse.json({ error: "value é obrigatório" }, { status: 400 });
  }

  // S3a (K4, K5): a venda manual exige o produto do catálogo. O id vai gravado no item, e é
  // por ele que o kit degustação é reconhecido; o tipo sai do produto, salvo correção do vendedor.
  const tipagem = resolverTipoDaVendaManual(body);
  if (!tipagem.ok) return NextResponse.json({ error: tipagem.error }, { status: 400 });

  // Vínculo de deal é obrigatório: deal_id existente OU new_deal para criar inline.
  const hasExistingDeal = !!body.deal_id;
  const hasNewDeal = !!body.new_deal?.title?.trim() && !!body.new_deal?.pipeline_id;
  if (!hasExistingDeal && !hasNewDeal) {
    return NextResponse.json(
      { error: "Toda venda precisa estar vinculada a um deal. Selecione um deal ou crie um novo." },
      { status: 400 }
    );
  }

  // Resolve o deal_id: cria o deal inline quando necessário (antes de inserir a venda).
  let dealId: string | undefined = body.deal_id ?? undefined;
  let createdDealInline = false;
  if (!hasExistingDeal) {
    const pipelineId: string = body.new_deal.pipeline_id;
    const { data: firstStage, error: stageError } = await supabase
      .from("pipeline_stages")
      .select("id")
      .eq("pipeline_id", pipelineId)
      .eq("is_protected", false)
      .order("order_index", { ascending: true })
      .limit(1)
      .maybeSingle();
    if (stageError) return NextResponse.json({ error: stageError.message }, { status: 500 });
    if (!firstStage) return NextResponse.json({ error: "Funil não tem stages disponíveis." }, { status: 422 });

    const { data: createdDeal, error: dealError } = await supabase
      .from("deals")
      .insert({
        lead_id: body.lead_id,
        title: body.new_deal.title.trim(),
        value: Number(body.value) || 0,
        pipeline_id: pipelineId,
        stage_id: firstStage.id,
        stage: "novo",
      })
      .select("id")
      .single();
    if (dealError || !createdDeal) {
      return NextResponse.json({ error: dealError?.message || "Erro ao criar deal." }, { status: 500 });
    }
    dealId = createdDeal.id;
    createdDealInline = true;
  }

  const linha = {
    lead_id: body.lead_id,
    sold_at: body.sold_at || new Date().toISOString(),
    value: Number(body.value),
    product: body.product.trim(),
    sold_by: body.sold_by || null,
    deal_id: dealId,
    conversation_id: body.conversation_id || null,
    notes: body.notes?.trim() || null,
    // Explicito de proposito: o DEFAULT da coluna e 'crm', que significa
    // "criada no CRM E virou pedido no Bling". Esta rota e o caminho SEM
    // pedido no ERP, entao 'manual' e o valor correto.
    origin: "manual",
  };
  const gravar = (campos: Record<string, unknown>) =>
    supabase
      .from("sales")
      .insert(campos)
      .select("*, leads(id, name, phone, company), deals(id, title)")
      .single();

  let { data, error } = await gravar({ ...linha, tipo: tipagem.tipo, tipo_fonte: tipagem.tipo_fonte });
  if (faltaColunaDoTipo(error)) {
    // O código sobe antes da migração: sem as colunas, a venda entra como entrava.
    ({ data, error } = await gravar(linha));
  }

  if (error) {
    // Compensação: se criamos o deal inline e a venda falhou, remove o deal órfão.
    if (createdDealInline && dealId) {
      await supabase.from("deals").delete().eq("id", dealId);
    }
    return NextResponse.json({ error: error.message }, { status: 500 });
  }

  // Item da venda com o id do produto (K4). Vem ANTES do gatilho: quem decide o card depois da
  // venda (funil de Degustação) lê os itens. Falha aqui não desfaz a venda; fica no log.
  const { error: itemError } = await supabase.from("sale_items").insert({
    sale_id: data.id,
    bling_product_id: tipagem.bling_product_id,
    descricao: linha.product,
    quantidade: 1,
    valor_unitario: linha.value,
    total: linha.value,
    ordem: 0,
  });
  if (itemError) console.error("[sales] item da venda manual não gravado:", itemError.message);

  // Fire-and-forget: notify automation engine of the new sale
  const backendUrl = (process.env.NEXT_PUBLIC_FASTAPI_URL || "http://localhost:8000").replace(/\/+$/, "");
  void fetch(`${backendUrl}/api/automation/trigger`, {
    method: "POST",
    headers: { "Content-Type": "application/json" },
    body: JSON.stringify({
      event_type: "sale_created",
      lead_id: data.lead_id,
      data: {
        sale_id: data.id, value: data.value, product: data.product, deal_id: data.deal_id,
        tipo: tipagem.tipo,
      },
    }),
  }).catch(() => {});

  // G1 e E4 (05/12/2026): venda de kit degustação NÃO fecha o card como Ganho. O card vai para
  // o funil de Degustação, decidido no backend (app/leads/degustacao.py) a partir do gatilho acima.
  if (tipagem.tipo === "kit") return NextResponse.json(data, { status: 201 });

  // Move o deal vinculado para Fechado Ganho — escopado ao pipeline do próprio deal
  // (a key 'fechado_ganho' é única por pipeline; sem o filtro pegaríamos o stage de outro funil).
  const { data: dealRow } = await supabase
    .from("deals")
    .select("pipeline_id")
    .eq("id", dealId)
    .single();
  if (dealRow?.pipeline_id) {
    const { data: wonStage } = await supabase
      .from("pipeline_stages")
      .select("id")
      .eq("pipeline_id", dealRow.pipeline_id)
      .eq("key", "fechado_ganho")
      .maybeSingle();
    if (wonStage) {
      await supabase
        .from("deals")
        .update({ stage_id: wonStage.id, closed_at: new Date().toISOString(), updated_at: new Date().toISOString() })
        .eq("id", dealId);
    }
  }

  return NextResponse.json(data, { status: 201 });
}
