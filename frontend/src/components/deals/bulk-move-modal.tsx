"use client";

import { useState } from "react";
import type { Deal, Pipeline, PipelineStage } from "@/lib/types";
import { StageTargetPicker } from "@/components/deals/stage-target-picker";
import { lostReasonLabel, type LostReasonValue } from "@/lib/lost-reason";

interface BulkMoveModalProps {
  count: number;
  /** Os deals selecionados, para conferencia antes de confirmar. */
  deals: Deal[];
  pipelines: Pipeline[];
  currentPipelineId: string;
  currentStages: PipelineStage[];
  /** Progresso do lote em andamento; null quando parado. */
  progress: { done: number; total: number } | null;
  onClose: () => void;
  /** `lost` vem preenchido quando o destino é uma etapa de perda (F8: motivo obrigatório). */
  onMove: (pipelineId: string, stageId: string, lost: LostReasonValue | null) => Promise<void>;
}

function formatCurrency(value: number): string {
  return `R$ ${value.toLocaleString("pt-BR", { minimumFractionDigits: 0 })}`;
}

export function BulkMoveModal({
  count,
  deals,
  pipelines,
  currentPipelineId,
  currentStages,
  progress,
  onClose,
  onMove,
}: BulkMoveModalProps) {
  const [targetPipelineId, setTargetPipelineId] = useState(currentPipelineId);
  const [targetStageId, setTargetStageId] = useState("");
  const [confirmed, setConfirmed] = useState(false);
  // F8: motivo da perda, quando o destino é uma etapa de perda. Um motivo para o lote todo.
  const [lost, setLost] = useState<LostReasonValue | null>(null);

  const moving = progress !== null;
  // Trava dupla de proposito: a etapa nao vem pre-selecionada e o checkbox exige
  // um ato explicito. Mover em massa nao tem desfazer e dispara automacao por deal.
  const canMove = Boolean(targetStageId) && confirmed && !moving;

  async function handleMove() {
    if (!canMove) return;
    await onMove(targetPipelineId, targetStageId, lost);
  }

  return (
    <div
      className="fixed inset-0 bg-[#111111]/40 z-50 flex items-center justify-center p-4"
      onClick={() => { if (!moving) onClose(); }}
    >
      <div
        className="bg-white border border-[#dedbd6] rounded-[8px] w-full max-w-[460px] flex flex-col"
        onClick={(e) => e.stopPropagation()}
      >
        <div className="px-6 py-4 border-b border-[#dedbd6] flex items-center justify-between">
          <div>
            <h3 className="text-[16px] font-normal text-[#111111]" style={{ letterSpacing: "-0.48px", lineHeight: "1.00" }}>
              Mover deals
            </h3>
            <p className="text-[12px] text-[#7b7b78] mt-0.5">
              {count} deal{count !== 1 ? "s" : ""} selecionado{count !== 1 ? "s" : ""}
            </p>
          </div>
          <button
            onClick={onClose}
            disabled={moving}
            className="text-[#7b7b78] hover:text-[#111111] transition-colors disabled:opacity-40"
          >
            <svg width="16" height="16" viewBox="0 0 16 16" fill="none" stroke="currentColor" strokeWidth="2" strokeLinecap="round">
              <line x1="3" y1="3" x2="13" y2="13" />
              <line x1="13" y1="3" x2="3" y2="13" />
            </svg>
          </button>
        </div>

        <div className="px-6 py-4 space-y-4">
          {/* Lista o que vai ser movido. A selecao nao e podada quando os filtros
              mudam — de proposito, senao digitar na busca apagaria a selecao — entao
              um card marcado pode estar fora da tela na hora de confirmar. Sem esta
              lista, o usuario so via um numero e movia deal que nao lembrava ter
              marcado, disparando automacao (WhatsApp) pro lead. */}
          <div>
            <span className="text-[11px] uppercase tracking-[0.6px] text-[#7b7b78] block mb-1.5">
              Deals que serão movidos
            </span>
            <div className="border border-[#dedbd6] rounded-[6px] max-h-[160px] overflow-y-auto bg-[#faf9f6]">
              {deals.map((deal) => (
                <div
                  key={deal.id}
                  className="flex items-center gap-2 px-3 py-1.5 border-b border-[#dedbd6]/50 last:border-0"
                >
                  <span className="text-[12px] text-[#111111] flex-1 truncate">{deal.title}</span>
                  {deal.leads?.name && (
                    <span className="text-[11px] text-[#7b7b78] truncate max-w-[110px]">
                      {deal.leads.name}
                    </span>
                  )}
                  {deal.value > 0 && (
                    <span className="text-[11px] text-[#7b7b78] flex-shrink-0">
                      {formatCurrency(deal.value)}
                    </span>
                  )}
                </div>
              ))}
            </div>
          </div>

          <StageTargetPicker
            pipelines={pipelines}
            pipelineId={targetPipelineId}
            stageId={targetStageId}
            localPipelineId={currentPipelineId}
            localStages={currentStages}
            currentStageId={null}
            autoSelectFirstStage={false}
            disabled={moving}
            askLostReason
            onChange={(pipelineId, stageId, lostValue) => {
              setTargetPipelineId(pipelineId);
              setTargetStageId(stageId);
              setLost(lostValue ?? null);
            }}
          />
          {lost && (
            <p className="text-[12px] text-[#7b7b78]">
              Motivo da perda para os {count} deals: {lostReasonLabel(lost.lost_reason_code)}
            </p>
          )}

          {/* Trio de aviso ja estabelecido no projeto (esteiras-tab, templates-tab). */}
          <div className="bg-[#fff8e0] border border-[#eadfb4] rounded-[6px] px-3 py-2.5">
            <p className="text-[12px] text-[#7a5a00] leading-[1.5]">
              Esta ação move {count} deal{count !== 1 ? "s" : ""} e não pode ser desfeita.
              As automações da etapa de destino serão disparadas para cada lead.
            </p>
          </div>

          <label className="flex items-center gap-2.5 cursor-pointer">
            <input
              type="checkbox"
              checked={confirmed}
              disabled={moving}
              onChange={(e) => setConfirmed(e.target.checked)}
              className="w-4 h-4 accent-[#111111] cursor-pointer"
            />
            <span className="text-[13px] text-[#111111]">Confirmo que quero mover estes deals</span>
          </label>
        </div>

        <div className="px-6 py-4 border-t border-[#dedbd6] bg-[#faf9f6] flex gap-2 justify-end rounded-b-[8px]">
          <button
            onClick={onClose}
            disabled={moving}
            className="border border-[#dedbd6] text-[#313130] px-3 py-1.5 rounded-[4px] text-[13px] hover:border-[#111111] transition-colors disabled:opacity-40"
          >
            Cancelar
          </button>
          <button
            onClick={handleMove}
            disabled={!canMove}
            className="bg-[#111111] text-white px-[14px] py-2 rounded-[4px] text-[13px] transition-transform hover:scale-110 active:scale-[0.85] disabled:opacity-40 disabled:cursor-not-allowed disabled:hover:scale-100"
          >
            {progress
              ? `Movendo ${progress.done}/${progress.total}...`
              : `Mover ${count} deal${count !== 1 ? "s" : ""}`}
          </button>
        </div>
      </div>
    </div>
  );
}
