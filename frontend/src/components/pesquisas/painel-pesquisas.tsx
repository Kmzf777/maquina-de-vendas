"use client";

import { useCallback, useEffect, useRef, useState } from "react";
import Link from "next/link";
import type { ItemLista } from "@/lib/pesquisas";
import { PERIODOS, type Periodo, type Pesquisas } from "@/lib/pesquisas-leitura";

/**
 * Painel "Pesquisas" (S17, 07/12/2026): pesquisa de perda, NPS e kit, para o João e o Rafael.
 * Só leitura. Desenho: Canastra-Content-Creator/relatorios/crm-investigacao-2026-11-30/S17-desenho-perda-nps.md §6.
 */

const cartao = "bg-white border border-[#dedbd6] rounded-[8px] p-4";
const titulo = "text-[13px] uppercase tracking-[0.6px] text-[#313130] mb-3";
const rotuloNumero = "text-[12px] text-[#7b7b78]";
const numero = "text-[22px] text-[#111111] tabular-nums";

function pct(v: number | null): string {
  return v === null ? "—" : `${Math.round(v * 100)}%`;
}

function dataBr(iso: string): string {
  const [a, m, d] = iso.split("-");
  return a && m && d ? `${d}/${m}/${a}` : iso;
}

function Numero({ rotulo, valor }: { rotulo: string; valor: string | number }) {
  return (
    <div>
      <div className={numero}>{valor}</div>
      <div className={rotuloNumero}>{rotulo}</div>
    </div>
  );
}

function AvisoPoucas() {
  return (
    <p className="text-[12px] text-[#7b7b78] mt-3">Poucas respostas: indício, não medida.</p>
  );
}

function Lista({ nome, itens, vazio }: { nome: string; itens: ItemLista[]; vazio: string }) {
  return (
    <div>
      <h3 className="text-[13px] text-[#111111] mb-2">
        {nome} <span className="text-[#7b7b78]">({itens.length})</span>
      </h3>
      {itens.length === 0 ? (
        <p className="text-[12px] text-[#7b7b78]">{vazio}</p>
      ) : (
        <ul aria-label={nome} className="flex flex-col gap-1">
          {itens.map((i) => (
            <li key={`${i.lead_id}-${i.data}`} className="text-[13px] text-[#313130]">
              <Link href={`/conversas?lead_id=${i.lead_id}`} className="hover:underline">
                {`${dataBr(i.data)} · ${i.nome} · ${i.lead_curto} · ${i.detalhe}`}
              </Link>
            </li>
          ))}
        </ul>
      )}
    </div>
  );
}

function Barras({ itens }: { itens: Array<{ chave: string; rotulo: string; n: number }> }) {
  const maior = Math.max(1, ...itens.map((i) => i.n));
  return (
    <ul className="flex flex-col gap-1.5">
      {itens.map((i) => (
        <li key={i.chave} className="grid grid-cols-[minmax(0,1fr)_auto] items-center gap-2 text-[13px]">
          <div className="min-w-0">
            <span className="text-[#313130]">{i.rotulo}</span>
            <div className="h-1.5 bg-[#f1efec] rounded-full mt-0.5">
              <div className="h-1.5 bg-[#111111] rounded-full" style={{ width: `${(100 * i.n) / maior}%` }} />
            </div>
          </div>
          <span className="tabular-nums text-[#111111]">{i.n}</span>
        </li>
      ))}
    </ul>
  );
}

export function PainelPesquisasConteudo({ dados }: { dados: Pesquisas }) {
  const { perda, nps, kit } = dados;
  return (
    <div className="flex flex-col gap-4">
      <section aria-label="Pesquisa de perda" className={cartao}>
        <h2 className={titulo}>Pesquisa de perda</h2>
        {perda.enviadas === 0 ? (
          <p className="text-[13px] text-[#7b7b78]">Nenhuma pesquisa enviada no período.</p>
        ) : (
          <>
            <div className="grid grid-cols-2 sm:grid-cols-5 gap-3">
              <Numero rotulo="enviadas" valor={perda.enviadas} />
              <Numero rotulo="respondidas" valor={perda.respondidas} />
              <Numero rotulo="taxa de resposta" valor={pct(perda.taxa_resposta)} />
              <Numero rotulo="pediram para sair" valor={perda.sairam} />
              <Numero rotulo="sem resposta (7 dias)" valor={perda.sem_resposta} />
            </div>
            {perda.saida_alta && (
              <p className="mt-3 text-[13px] px-2 py-1.5 rounded-[4px] bg-[#fdecec] text-[#c41c1c]">
                Saída acima de 2% dos enviados ({pct(perda.taxa_saida)}): sinal de parar a pesquisa.
              </p>
            )}
            {perda.motivos.length > 0 && (
              <div className="mt-4">
                <h3 className="text-[13px] text-[#111111] mb-2">Motivos</h3>
                <Barras itens={perda.motivos.map((m) => ({ chave: m.code, rotulo: m.label, n: m.n }))} />
              </div>
            )}
            {perda.concorrentes.length > 0 && (
              <p className="mt-3 text-[13px] text-[#313130]">
                Marcas citadas: {perda.concorrentes.map((c) => `${c.nome} (${c.n})`).join(", ")}
              </p>
            )}
            {perda.poucas && <AvisoPoucas />}
          </>
        )}
      </section>

      <section aria-label="Quem chamar" className={`${cartao} grid gap-4 md:grid-cols-3`}>
        <Lista nome="Querem comprar" itens={perda.querem_comprar} vazio="Ninguém por enquanto." />
        <Lista nome="Chamar em" itens={perda.chamar_em} vazio="Nenhuma data pedida." />
        <Lista nome="Avisar se a condição mudar" itens={perda.avisar} vazio="Ninguém por enquanto." />
      </section>

      <section aria-label="NPS" className={cartao}>
        <h2 className={titulo}>NPS</h2>
        {nps.enviadas === 0 ? (
          <p className="text-[13px] text-[#7b7b78]">Nenhuma pesquisa enviada no período.</p>
        ) : (
          <>
            <div className="grid grid-cols-2 sm:grid-cols-5 gap-3">
              <Numero rotulo="NPS (−100 a 100)" valor={nps.nps ?? "—"} />
              <Numero rotulo="nota média" valor={nps.media === null ? "—" : nps.media.toFixed(1).replace(".", ",")} />
              <Numero rotulo="respostas" valor={`${nps.respondidas} de ${nps.enviadas}`} />
              <Numero rotulo="promotores (9–10)" valor={nps.promotores} />
              <Numero rotulo="detratores (0–6)" valor={nps.detratores} />
            </div>
            <div className="mt-4">
              <Lista nome="Notas de 0 a 6" itens={nps.notas_baixas} vazio="Nenhuma nota baixa." />
            </div>
            {nps.poucas && <AvisoPoucas />}
          </>
        )}
      </section>

      <section aria-label="Kit Degustação" className={cartao}>
        <h2 className={titulo}>Kit Degustação: o café serviu?</h2>
        {kit.total === 0 ? (
          <p className="text-[13px] text-[#7b7b78]">Nenhuma resposta do kit no período.</p>
        ) : (
          <div className="grid grid-cols-3 gap-3">
            <Numero rotulo="Serviu" valor={kit.serviu} />
            <Numero rotulo="Mais ou menos" valor={kit.mais_ou_menos} />
            <Numero rotulo="Não serviu" valor={kit.nao_serviu} />
          </div>
        )}
      </section>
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
