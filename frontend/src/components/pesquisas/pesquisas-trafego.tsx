"use client";

import { useEffect, useRef, useState } from "react";
import { Skeleton } from "@/components/ui/skeleton";
import { diasDaTelaDeTrafego, type Pesquisas } from "@/lib/pesquisas-leitura";
import { NpsPorSegmento } from "@/components/pesquisas/nps-segmentos";
import { PerdaResumo } from "@/components/pesquisas/perda-resumo";

/**
 * Abas "NPS" (H57) e "Perda" (H67) do Relatório Campanhas. Lê /api/me/pesquisas (admin vê tudo)
 * com o período da tela, arredondado para 30, 90 ou 180 dias.
 */
export function PesquisasTrafego({ aba, period, refreshTick }: { aba: "nps" | "perda"; period: string; refreshTick: number }) {
  const dias = diasDaTelaDeTrafego(period);
  const [dados, setDados] = useState<Pesquisas | null>(null);
  const [erro, setErro] = useState(false);
  const pedido = useRef(0);

  useEffect(() => {
    const meu = ++pedido.current;
    fetch(`/api/me/pesquisas?dias=${dias}`, { cache: "no-store" })
      .then(async (res) => {
        if (!res.ok) throw new Error(String(res.status));
        const corpo = (await res.json()) as Pesquisas;
        if (meu !== pedido.current) return;
        setDados(corpo);
        setErro(false);
      })
      .catch(() => {
        if (meu === pedido.current) setErro(true);
      });
  }, [dias, refreshTick]);

  if (erro) return <p className="text-[14px] text-[#7b7b78] py-8 text-center">Não foi possível ler as pesquisas agora.</p>;
  if (!dados) return <Skeleton className="h-[220px] w-full rounded-[8px]" />;
  return (
    <div className="flex flex-col gap-4">
      <p className="text-[12px] text-[#7b7b78]">Pesquisas enviadas nos últimos {dados.dias} dias.</p>
      {aba === "nps" ? <NpsPorSegmento nps={dados.nps} /> : <PerdaResumo perda={dados.perda} />}
    </div>
  );
}
