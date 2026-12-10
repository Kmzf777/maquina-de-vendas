"use client";

import { useMemo, useState } from "react";
import { LostReasonModal } from "@/components/deals/lost-reason-modal";
import { useStagesByPipeline } from "@/hooks/use-stages-by-pipeline";
import { distinctPipelineIds, type LeadDeal } from "@/lib/deal-rows";
import type { LostReasonValue } from "@/lib/lost-reason";
import { cardsParaPerder, etapaDePerda, patchDesfazerPerda } from "@/lib/marcar-perdido";

/**
 * Botão "Marcar como perdido" no painel do lead (H69, 08/12/2026). Lead sem card aberto: o
 * botão não aparece. Um card: abre a janela do motivo. Mais de um: pergunta o funil antes.
 * Confirmar grava etapa + motivo num PATCH só (cancelar não move nada); depois, "Desfazer".
 */
interface Props {
  deals: LeadDeal[];
  /** Recarrega os cards do painel depois de mover ou desfazer. */
  onMudou: () => Promise<void> | void;
}

interface Feito {
  dealId: string;
  etapaAnteriorId: string;
  funil: string;
}

async function patch(dealId: string, corpo: Record<string, unknown>): Promise<string | null> {
  try {
    const r = await fetch(`/api/deals/${dealId}`, {
      method: "PATCH",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify(corpo),
    });
    if (r.ok) return null;
    const b = await r.json().catch(() => ({}));
    return (b as { error?: string }).error || `Não foi possível mover o card (${r.status}).`;
  } catch {
    return "Não foi possível falar com o servidor.";
  }
}

export function MarcarPerdido({ deals, onMudou }: Props) {
  const abertos = useMemo(() => cardsParaPerder(deals), [deals]);
  const pipelineIds = useMemo(() => distinctPipelineIds(abertos), [abertos]);
  const { stagesByPipeline } = useStagesByPipeline(pipelineIds);

  const [escolhendo, setEscolhendo] = useState(false);
  const [escolhido, setEscolhido] = useState<string | null>(null);
  const [alvo, setAlvo] = useState<LeadDeal | null>(null);
  const [erro, setErro] = useState<string | null>(null);
  const [feito, setFeito] = useState<Feito | null>(null);
  const [desfazendo, setDesfazendo] = useState(false);

  if (abertos.length === 0 && !feito) return null;

  const nomeFunil = (d: LeadDeal) => d.pipelines?.name ?? "funil sem nome";

  function abrirMotivo(d: LeadDeal) {
    setEscolhendo(false);
    setErro(null);
    if (!etapaDePerda(stagesByPipeline, d.pipeline_id)) {
      setErro(`O funil ${nomeFunil(d)} não tem a etapa Perdido. Mova o card pelo quadro.`);
      return;
    }
    setAlvo(d);
  }

  function clicar() {
    setFeito(null);
    if (abertos.length === 1) return abrirMotivo(abertos[0]);
    setEscolhido(abertos[0].id);
    setEscolhendo(true);
  }

  async function confirmar(motivo: LostReasonValue) {
    const d = alvo;
    const etapa = d && etapaDePerda(stagesByPipeline, d.pipeline_id);
    if (!d || !etapa) return;
    const falha = await patch(d.id, { stage_id: etapa.id, ...motivo });
    setAlvo(null);
    if (falha) {
      setErro(falha);
      return;
    }
    setFeito({ dealId: d.id, etapaAnteriorId: d.stage_id ?? "", funil: nomeFunil(d) });
    await onMudou();
  }

  async function desfazer() {
    if (!feito || !feito.etapaAnteriorId) return;
    setDesfazendo(true);
    const falha = await patch(feito.dealId, patchDesfazerPerda(feito.etapaAnteriorId));
    setDesfazendo(false);
    if (falha) {
      setErro(falha);
      return;
    }
    setFeito(null);
    await onMudou();
  }

  return (
    <div className="px-4 py-2 border-b border-[#dedbd6] flex-shrink-0 space-y-2">
      {abertos.length > 0 && (
        <button
          type="button"
          onClick={clicar}
          className="w-full rounded-[4px] border border-[#dedbd6] bg-white px-3 py-1.5 text-[12px] font-medium text-[#991b1b] hover:border-[#991b1b] transition-colors"
        >
          Marcar como perdido
        </button>
      )}

      {escolhendo && (
        <fieldset className="rounded-[6px] border border-[#dedbd6] bg-[#faf9f6] p-2.5 space-y-1.5">
          <legend className="px-1 text-[11px] text-[#7b7b78]">Este lead tem card em mais de um funil. Qual vai para Perdido?</legend>
          {abertos.map((d) => (
            <label key={d.id} className="flex items-center gap-2 text-[12px] text-[#111111]">
              <input
                type="radio"
                name="card-perdido"
                checked={escolhido === d.id}
                onChange={() => setEscolhido(d.id)}
              />
              {nomeFunil(d)} · {d.pipeline_stages?.label ?? "—"}
            </label>
          ))}
          <div className="flex justify-end gap-2 pt-1">
            <button type="button" onClick={() => setEscolhendo(false)} className="text-[12px] text-[#7b7b78] hover:text-[#111111]">
              Cancelar
            </button>
            <button
              type="button"
              onClick={() => {
                const d = abertos.find((x) => x.id === escolhido);
                if (d) abrirMotivo(d);
              }}
              className="rounded-[4px] bg-[#111111] px-2.5 py-1 text-[12px] font-medium text-white hover:bg-[#313130]"
            >
              Continuar
            </button>
          </div>
        </fieldset>
      )}

      {erro && <p role="alert" className="text-[12px] text-[#991b1b]">{erro}</p>}

      {feito && (
        <p className="flex items-center justify-between gap-2 text-[12px] text-[#313130]">
          <span>Card de {feito.funil} movido para Perdido.</span>
          <button
            type="button"
            onClick={desfazer}
            disabled={desfazendo}
            className="font-medium text-[#111111] underline disabled:opacity-50"
          >
            Desfazer
          </button>
        </p>
      )}

      {alvo && (
        <LostReasonModal
          contexto={`O card de ${nomeFunil(alvo)} vai para Perdido.`}
          onCancel={() => setAlvo(null)}
          onConfirm={confirmar}
        />
      )}
    </div>
  );
}
