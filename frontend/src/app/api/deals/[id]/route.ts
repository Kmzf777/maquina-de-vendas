import { NextResponse, type NextRequest } from "next/server";
import { getServiceSupabase } from "@/lib/supabase/api";
import { assertCanWriteDealsInPipeline, getAllowedPipelineIds } from "@/lib/supabase/pipeline-access";
import { resolveEffectivePipelineId } from "@/lib/deal-patch-guard";
import { FK_VIOLATION, validarVendedorId } from "@/lib/vendedor-id";
import { isLostStage, lostReasonRequiredError, validateLostReasonPatch } from "@/lib/lost-reason";

// Etapas que encerram o card sem gravar closed_at aqui: entrar nelas não "reabre" nada.
const ETAPAS_QUE_FECHAM_SEM_DATA = ["encerrado", "recuperado", "descadastrado"];

export async function GET(
  _request: NextRequest,
  { params }: { params: Promise<{ id: string }> }
) {
  const { id } = await params;
  const supabase = await getServiceSupabase();
  const { data, error } = await supabase
    .from("deals")
    .select("*, leads(id, name, company, phone, nome_fantasia, notes), pipeline_stages(id, label, key, dot_color, order_index, is_protected)")
    .eq("id", id)
    .maybeSingle();
  if (error) return NextResponse.json({ error: error.message }, { status: 500 });
  if (!data) return NextResponse.json({ error: "Deal não encontrado." }, { status: 404 });

  // Escopo de leitura: vendedor só enxerga deals de funis próprios + universais.
  // Deal sem pipeline_id não tem funil para conferir → visível apenas para admin.
  // Devolve 404 (e não 403) de propósito: 403 confirmaria a existência do deal,
  // vazando informação por enumeração de id.
  let allowed: string[] | null;
  try {
    allowed = await getAllowedPipelineIds(supabase);
  } catch {
    return NextResponse.json({ error: "Não autenticado" }, { status: 401 });
  }
  if (allowed !== null && (!data.pipeline_id || !allowed.includes(data.pipeline_id))) {
    return NextResponse.json({ error: "Deal não encontrado." }, { status: 404 });
  }

  return NextResponse.json(data);
}

export async function PATCH(
  request: NextRequest,
  { params }: { params: Promise<{ id: string }> }
) {
  const { id } = await params;
  const body = await request.json();
  const supabase = await getServiceSupabase();

  // F4: motivo estruturado; fora da lista, não. Ausente só é aceito quando o card NÃO está
  // entrando numa etapa de perda (F8, mais abaixo, depois de resolver a etapa de destino).
  const lostError = validateLostReasonPatch(body);
  if (lostError) return NextResponse.json({ error: lostError }, { status: 400 });

  const updates: Record<string, unknown> = { ...body, updated_at: new Date().toISOString() };
  if ("assigned_to" in body) {
    const vendedor = validarVendedorId(body.assigned_to);
    if (!vendedor.ok) return NextResponse.json({ error: vendedor.error }, { status: 400 });
    updates.assigned_to = vendedor.value;
  }

  // Capture current stage_id before update to detect stage changes
  const { data: currentDeal } = await supabase
    .from("deals")
    .select("stage_id, lead_id, pipeline_id")
    .eq("id", id)
    .single();
  if (!currentDeal) return NextResponse.json({ error: "Deal não encontrado." }, { status: 404 });
  const oldStageId = currentDeal.stage_id ?? null;

  // Guarda: precisa poder escrever no funil de origem
  if (currentDeal.pipeline_id) {
    const guardSrc = await assertCanWriteDealsInPipeline(supabase, currentDeal.pipeline_id);
    if (!guardSrc.ok) return NextResponse.json({ error: guardSrc.error }, { status: guardSrc.status });
  }
  // Movimentação entre funis: precisa poder escrever também no destino
  if (body.pipeline_id && body.pipeline_id !== currentDeal.pipeline_id) {
    const guardDst = await assertCanWriteDealsInPipeline(supabase, body.pipeline_id);
    if (!guardDst.ok) return NextResponse.json({ error: guardDst.error }, { status: guardDst.status });
  }

  // Se stage_id foi fornecido, detectar se é stage protegido para setar closed_at.
  // O select traz `pipeline_id` junto (sem request extra) porque a mesma linha serve de
  // trava: até aqui, quem garantia que a etapa pertence ao funil era só o cliente
  // (StageTargetPicker), e cinco bugs dessa forma exata — card gravado com etapa de
  // outro funil e desaparecendo do board de destino — já saíram em review neste repo.
  // maybeSingle() em vez de single(): etapa inexistente precisa virar 422, não exceção.
  let newStageKey: string | null = null;
  if (body.stage_id) {
    const { data: stage } = await supabase
      .from("pipeline_stages")
      .select("key, pipeline_id")
      .eq("id", body.stage_id)
      .maybeSingle();

    const effectivePipelineId = resolveEffectivePipelineId(body, currentDeal);
    // Funil efetivo null = deal legado sem pipeline_id: não há par para conferir e a
    // trava se cala, para não mudar o comportamento desses deals.
    if (effectivePipelineId && (!stage || stage.pipeline_id !== effectivePipelineId)) {
      return NextResponse.json(
        { error: "A etapa escolhida não pertence ao funil de destino." },
        { status: 422 }
      );
    }

    // F8 (decisão 47): entrar numa etapa de perda exige o motivo, venha de onde vier
    // (card, lote, conversa). Antes do update: nada é gravado sem ele.
    const semMotivo = lostReasonRequiredError(stage, body.stage_id, oldStageId, body);
    if (semMotivo) return NextResponse.json({ error: semMotivo }, { status: 400 });

    newStageKey = stage?.key ?? null;
    if (stage?.key === "fechado_ganho" || isLostStage(stage)) {
      updates.closed_at = new Date().toISOString();
    } else if (
      stage &&
      body.stage_id !== oldStageId &&
      !ETAPAS_QUE_FECHAM_SEM_DATA.includes(stage.key ?? "") &&
      !("closed_at" in body)
    ) {
      // H95 (09/12/2026): arrastar para fora de Ganho/Perdido deixava o closed_at antigo e o
      // card seguia "fechado" para o resto do sistema. Mesmo efeito do botão Reabrir.
      updates.closed_at = null;
      updates.lost_reason = null;
    }
  }

  const { data, error } = await supabase
    .from("deals")
    .update(updates)
    .eq("id", id)
    .select("*, leads(id, name, company, phone, nome_fantasia, notes), pipeline_stages(id, label, key, dot_color, order_index, is_protected)")
    .single();

  if (error?.code === FK_VIOLATION && updates.assigned_to) {
    return NextResponse.json({ error: "Vendedor não cadastrado." }, { status: 400 });
  }
  if (error) return NextResponse.json({ error: error.message }, { status: 500 });

  // Fire automation triggers if stage changed (fire-and-forget)
  if (body.stage_id && body.stage_id !== oldStageId && newStageKey) {
    const leadId = currentDeal?.lead_id ?? data?.lead_id;
    if (leadId) {
      const backendUrl = (process.env.NEXT_PUBLIC_FASTAPI_URL || "http://localhost:8000").replace(/\/+$/, "");
      const triggerPromises: Promise<Response>[] = [
        fetch(`${backendUrl}/api/automation/trigger`, {
          method: "POST",
          headers: { "Content-Type": "application/json" },
          body: JSON.stringify({
            event_type: "deal_stage_enter",
            lead_id: leadId,
            data: { stage: newStageKey, deal_id: id },
          }),
        }),
      ];
      // 'perdido' também (funis da Valéria): antes o evento só saía para 'fechado_perdido'.
      if (isLostStage({ key: newStageKey })) {
        triggerPromises.push(
          fetch(`${backendUrl}/api/automation/trigger`, {
            method: "POST",
            headers: { "Content-Type": "application/json" },
            body: JSON.stringify({
              event_type: "deal_closed_lost",
              lead_id: leadId,
              data: { deal_id: id, lost_reason_code: body.lost_reason_code ?? null },
            }),
          })
        );
      }
      void Promise.allSettled(triggerPromises);
    }
  }

  return NextResponse.json(data);
}

export async function DELETE(
  _request: NextRequest,
  { params }: { params: Promise<{ id: string }> }
) {
  const { id } = await params;
  const supabase = await getServiceSupabase();

  const { data: deal } = await supabase
    .from("deals")
    .select("pipeline_id")
    .eq("id", id)
    .single();
  if (deal?.pipeline_id) {
    const guard = await assertCanWriteDealsInPipeline(supabase, deal.pipeline_id);
    if (!guard.ok) return NextResponse.json({ error: guard.error }, { status: guard.status });
  }

  const { error } = await supabase.from("deals").delete().eq("id", id);
  if (error) return NextResponse.json({ error: error.message }, { status: 500 });
  return NextResponse.json({ ok: true });
}
