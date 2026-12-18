"use client";

import { useCallback, useEffect, useState } from "react";
import Link from "next/link";
import type { FunilReposicao, ItemAviso } from "@/lib/aviso-em-atencao";
import { avisosParaTocar, gravarTocados, lerTocados } from "@/lib/aviso-em-atencao-som";
import { tocarSomDeLeadNovo } from "@/lib/repasse-aviso";

/**
 * Pop-up "estes clientes pararam de comprar e foram para Em atenção" (S16b; H79, respostas 12 e
 * 13 A). Janela no meio da tela, com a lista de todos desde a última vez e o botão "Vi". O João e
 * os administradores veem; cada um marca o seu. Cliente sem card: escolher onde o card fica.
 */

const INTERVALO_MS = 5 * 60_000;

const ROTULO_ORIGEM = { regua: "lembrete automático", alerta: "alerta de ciclo" } as const;

const botaoCheio =
  "inline-flex items-center justify-center bg-[#111111] text-white px-[14px] py-2 rounded-[4px] text-[14px] min-h-[40px] hover:opacity-85 transition-opacity disabled:opacity-40";
const botaoVazado =
  "inline-flex items-center justify-center border border-[#dedbd6] text-[#313130] px-[12px] py-2 rounded-[4px] text-[13px] min-h-[36px] hover:border-[#111111] transition-colors disabled:opacity-40";

const reais = (v: number) => `R$ ${Math.round(v).toLocaleString("pt-BR")}`;

function Linha({ item, onEscolher }: { item: ItemAviso; onEscolher: (id: string, funil: FunilReposicao) => Promise<void> }) {
  const [salvando, setSalvando] = useState(false);
  const [falhou, setFalhou] = useState(false);
  const nome = item.nome ?? "Cliente sem nome";
  const precisa = item.precisa_card && !item.deal_id;

  async function escolher(funil: FunilReposicao) {
    setSalvando(true);
    setFalhou(false);
    try {
      await onEscolher(item.id, funil);
    } catch {
      setFalhou(true);
    } finally {
      setSalvando(false);
    }
  }

  const detalhe = [
    `${reais(item.valor_12m)} em 12 meses`,
    item.dias_sem_pedido !== null ? `${item.dias_sem_pedido} dias sem pedido` : null,
  ].filter(Boolean).join(" · ");

  return (
    <li className="border border-[#dedbd6] rounded-[8px] p-3">
      <div className="flex flex-wrap items-center justify-between gap-2">
        <div className="min-w-0">
          <p className="text-[15px] text-[#111111] truncate">
            {nome}
            {item.empresa && <span className="text-[#7b7b78]"> · {item.empresa}</span>}
          </p>
          <p className="text-[13px] text-[#7b7b78]">
            {detalhe} · <span>{ROTULO_ORIGEM[item.origem]}</span>
          </p>
        </div>
        <Link href={`/conversas?lead_id=${item.lead_id}`} className={botaoVazado} aria-label={`Abrir conversa de ${nome}`}>
          Abrir conversa
        </Link>
      </div>
      {precisa && (
        <div className="mt-2 flex flex-wrap items-center gap-2">
          <span className="text-[13px] text-[#b23c00]">Onde fica o card da {nome}?</span>
          <button type="button" className={botaoVazado} disabled={salvando} onClick={() => void escolher("atacado")}>
            Reposição Atacado
          </button>
          <button type="button" className={botaoVazado} disabled={salvando} onClick={() => void escolher("private_label")}>
            Reposição Private Label
          </button>
        </div>
      )}
      {falhou && <p role="alert" className="mt-1 text-[13px] text-[#c41c1c]">Não consegui criar o card. Tente de novo.</p>}
    </li>
  );
}

export function AvisoEmAtencaoJanela({
  itens, onVi, onEscolher,
}: {
  itens: ItemAviso[];
  onVi: (ids: string[]) => Promise<void>;
  onEscolher: (id: string, funil: FunilReposicao) => Promise<void>;
}) {
  const [salvando, setSalvando] = useState(false);
  const [falhou, setFalhou] = useState(false);
  if (itens.length === 0) return null;

  const prontos = itens.filter((i) => !(i.precisa_card && !i.deal_id)).map((i) => i.id);
  const n = itens.length;

  async function vi() {
    setSalvando(true);
    setFalhou(false);
    try {
      await onVi(prontos);
    } catch {
      setFalhou(true);
    } finally {
      setSalvando(false);
    }
  }

  return (
    <div className="fixed inset-0 z-40 flex items-center justify-center bg-black/50 p-4">
      <div role="dialog" aria-modal="true" aria-labelledby="aviso-em-atencao-titulo"
        className="bg-white rounded-[12px] w-full max-w-2xl max-h-[85vh] overflow-auto p-5 md:p-6 border-t-[6px] border-[#b23c00]">
        <h2 id="aviso-em-atencao-titulo" style={{ letterSpacing: "-0.4px" }} className="text-[22px] text-[#111111]">
          {n === 1 ? "1 cliente parou de comprar" : `${n} clientes pararam de comprar`} e {n === 1 ? "foi" : "foram"} para Em atenção
        </h2>
        <p className="text-[14px] text-[#313130] mt-1 mb-4">
          Compravam com frequência e passaram do tempo normal sem novo pedido. Nenhuma mensagem saiu para eles: chame você.
        </p>
        {/* H124: o que fazer com cada cliente, fixo. */}
        <p className="text-[14px] text-[#111111] font-medium bg-[#fff4ec] border border-[#f3d2bd] rounded-[6px] px-3 py-2 mb-4">
          Procure saber o que houve. Se tiver interesse, arraste o card de volta para a conversa; se não, marque Perdido.
        </p>
        <ul className="space-y-2">
          {itens.map((i) => <Linha key={i.id} item={i} onEscolher={onEscolher} />)}
        </ul>
        {prontos.length === 0 && (
          <p className="mt-3 text-[13px] text-[#7b7b78]">Escolha onde fica o card de cada cliente para fechar este aviso.</p>
        )}
        {falhou && <p role="alert" className="mt-3 text-[13px] text-[#c41c1c]">Não consegui salvar. Tente de novo.</p>}
        <div className="mt-4 flex justify-end">
          <button type="button" className={botaoCheio} disabled={prontos.length === 0 || salvando} onClick={() => void vi()}>
            Vi
          </button>
        </div>
      </div>
    </div>
  );
}

/** O pop-up com a leitura: montado no shell, em toda tela logada. */
export function AvisoEmAtencao() {
  const [itens, setItens] = useState<ItemAviso[]>([]);
  // Quem está logado, dito pela própria rota (sem outro cliente do Supabase no shell).
  const [quem, setQuem] = useState<{ userId: string; admin: boolean } | null>(null);

  // H124: o mesmo "barulhinho" do pop-up de repasse, só para aviso novo e só para quem atende.
  useEffect(() => {
    if (!quem || itens.length === 0) return;
    const tocados = lerTocados(localStorage, quem.userId);
    const novos = avisosParaTocar(itens, tocados, { admin: quem.admin });
    if (novos.length === 0) return;
    tocarSomDeLeadNovo();
    gravarTocados(localStorage, quem.userId, [...tocados, ...novos]);
  }, [itens, quem]);

  const buscar = useCallback(async () => {
    try {
      const res = await fetch("/api/me/avisos-em-atencao", { cache: "no-store" });
      if (!res.ok) return;
      const corpo = (await res.json()) as { itens?: ItemAviso[]; papel?: string; user_id?: string };
      if (corpo.user_id) {
        const userId = corpo.user_id;
        const admin = corpo.papel === "admin";
        setQuem((atual) => (atual?.userId === userId && atual.admin === admin ? atual : { userId, admin }));
      }
      setItens(corpo.itens ?? []);
    } catch {
      // Sem aviso nesta volta; tenta de novo na próxima.
    }
  }, []);

  useEffect(() => {
    // Primeira leitura logo depois de montar (fora do corpo do efeito).
    const primeira = setTimeout(() => void buscar(), 0);
    const relogio = setInterval(() => {
      if (document.visibilityState === "visible") void buscar();
    }, INTERVALO_MS);
    return () => {
      clearTimeout(primeira);
      clearInterval(relogio);
    };
  }, [buscar]);

  async function postar(url: string, corpo: unknown) {
    const res = await fetch(url, { method: "POST", headers: { "Content-Type": "application/json" }, body: JSON.stringify(corpo) });
    if (!res.ok) throw new Error(String(res.status));
  }

  return (
    <AvisoEmAtencaoJanela
      itens={itens}
      onVi={async (ids) => {
        await postar("/api/me/avisos-em-atencao/vistos", { ids });
        await buscar();
      }}
      onEscolher={async (id, funil) => {
        await postar("/api/me/avisos-em-atencao/card", { aviso_id: id, funil });
        await buscar();
      }}
    />
  );
}
