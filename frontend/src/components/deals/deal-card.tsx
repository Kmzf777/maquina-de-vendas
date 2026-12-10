import type { Deal } from "@/lib/types";
import { PIPELINE_DEGUSTACAO, ROTULO_SEGMENTO_A_DEFINIR } from "@/lib/degustacao";
import { motivoDoCard, nomeDoCard, resumoDoRepasse, segmentoDoCard } from "@/lib/card-do-funil";
import { nomeDoVendedor, useVendedores } from "@/components/vendedor-select";
import { SeloCiclo } from "@/components/alerta-ciclo/selo-ciclo";

function formatCurrency(value: number): string {
  if (value === 0) return "";
  return `R$ ${value.toLocaleString("pt-BR", { minimumFractionDigits: 0 })}`;
}

function daysInStage(updatedAt: string): number {
  return Math.floor((Date.now() - new Date(updatedAt).getTime()) / (1000 * 60 * 60 * 24));
}

interface DealCardProps {
  deal: Deal;
  onClick: (deal: Deal) => void;
  /** Modo seleção em massa: mostra o quadrado e troca o clique por "marcar". */
  selectable?: boolean;
  selected?: boolean;
}

export function DealCard({ deal, onClick, selectable = false, selected = false }: DealCardProps) {
  // S13 (H11): a frente do card diz quem é o lead, por que chegou, o ramo e uma linha do que
  // ele respondeu. O título gravado pelo repasse é texto de auditoria e fica só na dica.
  const displayName = nomeDoCard(deal);
  const initial = displayName[0]?.toUpperCase() || "?";
  const motivo = motivoDoCard(deal.title, displayName);
  const resumo = resumoDoRepasse(deal.leads?.notes);
  // S3a (K8, E17): na Degustação o segmento do card é quem diz para qual Reposição ele vai;
  // sem segmento, o card avisa que falta definir (o João escolhe em /conversas). Nos outros
  // funis vale também o segmento do lead, e a falta dele aparece como "Ramo a definir".
  const segmento = segmentoDoCard(deal);
  const categoryInfo = segmento === "a_definir" ? null : segmento;
  const rotuloADefinir =
    segmento !== "a_definir" ? null
      : deal.pipeline_id === PIPELINE_DEGUSTACAO ? ROTULO_SEGMENTO_A_DEFINIR : "Ramo a definir";
  const days = daysInStage(deal.updated_at);
  // assigned_to é o id de `vendedores` (b67f1c6b): a inicial vem do nome cadastrado.
  const assignedName = nomeDoVendedor(useVendedores(), deal.assigned_to);
  const assignedInitial = assignedName?.[0]?.toUpperCase();

  return (
    <button
      onClick={() => onClick(deal)}
      aria-pressed={selectable ? selected : undefined}
      title={deal.title}
      className={`bg-white border rounded-[8px] p-3 mx-2 mb-2 cursor-pointer transition-colors w-[calc(100%-16px)] text-left ${
        selectable && selected ? "border-[#111111]" : "border-[#dedbd6] hover:border-[#111111]"
      }`}
    >
      <div className="flex items-start justify-between mb-2">
        {selectable && (
          // Span estilizado, não input real: um elemento interativo dentro de <button>
          // é HTML inválido e engoliria o clique do card.
          <span
            className={`w-4 h-4 rounded-[3px] border flex items-center justify-center flex-shrink-0 mr-2 mt-[1px] ${
              selected ? "bg-[#111111] border-[#111111]" : "bg-white border-[#dedbd6]"
            }`}
          >
            {selected && (
              <svg aria-hidden="true" width="10" height="10" viewBox="0 0 24 24" fill="none" stroke="#ffffff" strokeWidth="4" strokeLinecap="round" strokeLinejoin="round">
                <path d="M20 6L9 17l-5-5" />
              </svg>
            )}
          </span>
        )}
        <div className="w-6 h-6 rounded-full bg-[#dedbd6] flex items-center justify-center text-[10px] font-normal text-[#111111] flex-shrink-0 mr-2">
          {initial}
        </div>
        <p className="text-[13px] font-medium text-[#111111] truncate flex-1 leading-6">{displayName}</p>
        {deal.value > 0 && (
          <span className="text-[12px] text-[#7b7b78] ml-2 flex-shrink-0">
            {formatCurrency(deal.value)}
          </span>
        )}
      </div>
      {motivo && <p className="text-[12px] text-[#313130] truncate mb-1">{motivo}</p>}
      {resumo && (
        <p data-testid="card-resumo" className="text-[11px] leading-snug text-[#7b7b78] line-clamp-2 mb-2">
          {resumo}
        </p>
      )}
      <div className="flex items-center gap-1.5 flex-wrap">
        {categoryInfo && (
          <span
            className="text-[9px] px-2 py-0.5 rounded-[4px] uppercase tracking-[0.4px]"
            style={{ backgroundColor: categoryInfo.color + "22", color: categoryInfo.color }}
          >
            {categoryInfo.label}
          </span>
        )}
        {rotuloADefinir && (
          <span className="text-[9px] px-2 py-0.5 rounded-[4px] uppercase tracking-[0.4px] bg-[#faf9f6] text-[#7b7b78] border border-dashed border-[#7b7b78]">
            {rotuloADefinir}
          </span>
        )}
        <SeloCiclo leadId={deal.lead_id} />
        {days > 0 && (
          <span className={`text-[9px] px-2 py-0.5 rounded-[4px] ${days > 7 ? "bg-[#fee2e2] text-[#991b1b]" : "bg-[#faf9f6] text-[#7b7b78] border border-[#dedbd6]"}`}>
            {days}d
          </span>
        )}
        {assignedInitial && (
          <span title={assignedName ?? undefined} className="ml-auto w-5 h-5 rounded-[4px] bg-[#faf9f6] border border-[#dedbd6] flex items-center justify-center text-[9px] text-[#111111]">
            {assignedInitial}
          </span>
        )}
      </div>
    </button>
  );
}
