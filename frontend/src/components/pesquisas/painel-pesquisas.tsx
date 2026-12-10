"use client";

import { useCallback, useEffect, useRef, useState } from "react";
import { PERIODOS, type Periodo, type Pesquisas } from "@/lib/pesquisas-leitura";
import { cartao, Numero, titulo, Vazio } from "@/components/pesquisas/partes";
import { PerdaResumo } from "@/components/pesquisas/perda-resumo";

/**
 * Painel "Pesquisas" (S17, 07/12/2026): pesquisa de perda e kit, para o João e o Rafael.
 * O NPS fica na aba NPS do Relatório Campanhas (/trafego) (H57); a perda aparece aqui e lá (H67).
 * Só leitura. Desenho: Canastra-Content-Creator/relatorios/crm-investigacao-2026-11-30/S17-desenho-perda-nps.md.
 */

export function PainelPesquisasConteudo({ dados }: { dados: Pesquisas }) {
  const { perda, kit } = dados;
  return (
    <div className="flex flex-col gap-4">
      <PerdaResumo perda={perda} comListas />

      <section aria-label="Kit Degustação" className={cartao}>
        <h2 className={titulo}>Kit Degustação: o café serviu?</h2>
        {kit.total === 0 ? (
          <Vazio texto="Nenhuma resposta do kit no período." />
        ) : (
          <div className="grid grid-cols-3 gap-3">
            <Numero rotulo="Serviu" valor={kit.serviu} />
            <Numero rotulo="Mais ou menos" valor={kit.mais_ou_menos} />
            <Numero rotulo="Não serviu" valor={kit.nao_serviu} />
          </div>
        )}
      </section>

      <p className="text-[12px] text-[#7b7b78]">NPS fica em Relatório Campanhas, aba NPS.</p>
    </div>
  );
}

export function PainelPesquisas() {
  const [dias, setDias] = useState<Periodo>(90);
  const [dados, setDados] = useState<Pesquisas | null>(null);
  const [erro, setErro] = useState(false);
  const pedido = useRef(0);

  const buscar = useCallback(async () => {
    const meu = ++pedido.current;
    try {
      const res = await fetch(`/api/me/pesquisas?dias=${dias}`, { cache: "no-store" });
      if (!res.ok) throw new Error(String(res.status));
      const corpo = (await res.json()) as Pesquisas;
      if (meu !== pedido.current) return;
      setDados(corpo);
      setErro(false);
    } catch {
      if (meu === pedido.current) setErro(true);
    }
  }, [dias]);

  useEffect(() => {
    void buscar();
  }, [buscar]);

  return (
    <div className="flex flex-col gap-4">
      <div className="flex flex-wrap items-center justify-between gap-2">
        <h1 className="text-[20px] text-[#111111]">Pesquisas</h1>
        <div role="group" aria-label="Período" className="flex gap-1">
          {PERIODOS.map((p) => (
            <button
              key={p}
              type="button"
              onClick={() => setDias(p)}
              aria-pressed={dias === p}
              className={`px-3 py-1.5 rounded-[4px] text-[13px] border ${
                dias === p ? "bg-[#111111] text-white border-[#111111]" : "border-[#dedbd6] text-[#313130]"
              }`}
            >
              {p} dias
            </button>
          ))}
        </div>
      </div>
      {erro && <p className="text-[13px] text-[#c41c1c]">Não consegui carregar as pesquisas. Tente de novo.</p>}
      {dados ? <PainelPesquisasConteudo dados={dados} /> : !erro && <p className="text-[13px] text-[#7b7b78]">Carregando…</p>}
    </div>
  );
}
