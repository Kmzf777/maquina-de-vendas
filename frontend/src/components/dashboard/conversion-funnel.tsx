"use client";

import type { DashboardConversion } from "./types";
import { FunnelBars } from "./funnel-bars";
import { fmtInt, fmtPct } from "./format";

// D7: "Ganho" conta oportunidades do funil, não vendas; a receita mora no Painel de vendas.
// Só aparece quando a RPC ainda é a antiga (sem a coluna de venda real).
const AJUDA_GANHO =
  "oportunidades marcadas como ganhas no funil. Vendas do Bling sem oportunidade não entram aqui; veja a receita no Painel de vendas.";

// F8 (30/11/2026): em out/2026 a coluna do Kanban dizia 0 e 17 leads da coorte tinham comprado.
const AJUDA_COMPROU =
  "leads desta coorte com pedido de verdade (Bling ou venda lançada no CRM) depois da entrada. Não depende de alguém mover o card.";

function fmtBRL(v: number): string {
  return v.toLocaleString("pt-BR", { style: "currency", currency: "BRL", maximumFractionDigits: 0 });
}

/**
 * Bloco "Conversão fim-a-fim": coorte de leads do período → repassados → compraram.
 * Três estados da decisão 22: repassado, qualificado (regra da política) e comprou;
 * "pediu humano" aparece à parte. handoff_rate vem pronto da rota; as demais taxas são
 * derivadas aqui com guarda de divisão por zero.
 */
export function ConversionFunnel({ data }: { data: DashboardConversion }) {
  const temVenda = data.bought !== null;
  const fim = temVenda ? (data.bought as number) : data.won;
  const repasseParaFim = data.with_handoff > 0 ? fim / data.with_handoff : 0;

  return (
    <div className="bg-white border border-[#dedbd6] rounded-[8px] p-5">
      <FunnelBars
        stages={[
          { label: "Leads", count: data.leads_total },
          {
            label: "Repassados",
            count: data.with_handoff,
            rateFromPrev: `${fmtPct(data.handoff_rate)} dos leads são repassados ao vendedor`,
          },
          temVenda
            ? {
                label: "Compraram",
                count: fim,
                rateFromPrev: `${fmtPct(repasseParaFim)} dos repassados compraram`,
                help: AJUDA_COMPROU,
              }
            : {
                label: "Ganho",
                count: fim,
                rateFromPrev: `${fmtPct(repasseParaFim)} dos handoffs viram ganho`,
                help: AJUDA_GANHO,
              },
        ]}
      />
      {data.qualified_politica !== null && (
        <p className="mt-4 text-[12px] text-[#7b7b78]">
          Qualificados pela política: {fmtInt(data.qualified_politica)}
          {data.pediu_humano !== null && <> · Pediram humano: {fmtInt(data.pediu_humano)}</>}
        </p>
      )}
      <p className="mt-4 pt-3 border-t border-[#f0ede8] text-[12px] text-[#7b7b78]">
        {temVenda ? (
          <>
            Fim-a-fim: {fmtPct(data.bought_rate ?? 0)} dos leads do período compraram
            {data.bought_value !== null && <> ({fmtBRL(data.bought_value)})</>}. Cards em
            &quot;Ganho&quot; no Kanban: {fmtInt(data.won)}.
          </>
        ) : (
          <>Fim-a-fim: {fmtPct(data.win_rate)} dos leads criados no período viram ganho.</>
        )}
      </p>
    </div>
  );
}
