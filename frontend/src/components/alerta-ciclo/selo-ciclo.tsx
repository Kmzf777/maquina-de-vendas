"use client";

import { useLeadsPassouDoCiclo } from "@/components/alerta-ciclo/use-alerta-ciclo";

/** Selo "Passou do ciclo" no card do quadro (H63). Some quando o alerta some. */
export function SeloCiclo({ leadId }: { leadId: string | null | undefined }) {
  const abertos = useLeadsPassouDoCiclo();
  if (!leadId || !abertos.has(leadId)) return null;
  return (
    <span
      title="Cliente passou do ciclo de recompra. Veja na fila do dia."
      className="text-[9px] px-2 py-0.5 rounded-[4px] uppercase tracking-[0.4px] bg-[#fff1e8] text-[#b23c00] border border-[#ffd2b8]"
    >
      Passou do ciclo
    </span>
  );
}
