"use client";

/**
 * Escolha do produto no catálogo para a venda MANUAL (S3a, decisão K4 do Rafael, 05/12/2026).
 *
 * Substitui o campo de texto livre "Produto / Serviço": com o produto escolhido aqui o id do
 * Bling vai junto com a venda, e o kit degustação passa a ser reconhecido (em 139 de 139 vendas
 * manuais desde julho não havia item nenhum). O catálogo é o espelho local (`/api/bling/products`),
 * que responde mesmo com o Bling fora do ar. A venda manual não tem conta escolhida, então a
 * busca passa por todas as contas do Bling: os kits existem nas duas.
 *
 * Os kits vêm primeiro e marcados, como no seletor do pedido (`bling-order-form.tsx`, E4).
 */
import { useEffect, useRef, useState } from "react";
import { Input } from "@/components/ui/input";
import type { BlingProduct } from "@/lib/bling-order-state";
import { TERMO_KIT, comKitsNoTopo, ehKitDegustacao, kitsPrimeiro } from "@/components/sales/kits";

interface Props {
  selecionado: BlingProduct | null;
  onEscolher: (produto: BlingProduct) => void;
  /** Slugs das contas Bling conectadas. Vazio = uma busca só, na conta padrão do backend. */
  contas?: string[];
}

async function buscar(termo: string, limite: number, contas: string[]): Promise<BlingProduct[]> {
  const alvos = contas.length > 0 ? contas : [null];
  // Uma conta que falha (sem espelho, desconectada) não esconde o catálogo da outra.
  const tentativas = await Promise.allSettled(
    alvos.map(async (conta) => {
      const qs = new URLSearchParams({ limit: String(limite) });
      if (termo) qs.set("q", termo);
      if (conta) qs.set("account", conta);
      const r = await fetch(`/api/bling/products?${qs.toString()}`);
      if (!r.ok) throw new Error("http");
      const d = await r.json();
      return (Array.isArray(d?.data) ? d.data : []) as BlingProduct[];
    }),
  );
  const paginas = tentativas.flatMap((t) => (t.status === "fulfilled" ? [t.value] : []));
  if (paginas.length === 0) throw new Error("catalogo");
  const vistos = new Set<number>();
  return paginas.flat().filter((p) => (vistos.has(p.id) ? false : (vistos.add(p.id), true)));
}

export function ProdutoCatalogoPicker({ selecionado, onEscolher, contas = [] }: Props) {
  const [busca, setBusca] = useState("");
  const [kits, setKits] = useState<BlingProduct[]>([]);
  const [resultados, setResultados] = useState<BlingProduct[]>([]);
  const [falha, setFalha] = useState<string | null>(null);
  const pedidoRef = useRef(0);
  const chaveContas = contas.join(",");

  useEffect(() => {
    let vivo = true;
    buscar(TERMO_KIT, 20, chaveContas ? chaveContas.split(",") : [])
      .then((lista) => vivo && setKits(lista.filter(ehKitDegustacao)))
      .catch(() => undefined);
    return () => {
      vivo = false;
    };
  }, [chaveContas]);

  useEffect(() => {
    const termo = busca.trim();
    const timer = setTimeout(() => {
      const meu = ++pedidoRef.current;
      buscar(termo, termo ? 50 : 100, chaveContas ? chaveContas.split(",") : [])
        .then((lista) => {
          if (meu !== pedidoRef.current) return;
          setResultados(lista);
          setFalha(null);
        })
        .catch(() => {
          if (meu !== pedidoRef.current) return;
          setFalha("Não foi possível carregar o catálogo de produtos.");
        });
    }, termo ? 250 : 0);
    return () => clearTimeout(timer);
  }, [busca, chaveContas]);

  const visiveis = busca.trim() ? kitsPrimeiro(resultados) : comKitsNoTopo(kits, resultados);

  return (
    <div>
      {selecionado && (
        <div className="mb-2 rounded-[4px] border border-[#dedbd6] bg-[#faf9f6] px-3 py-2 text-[14px] text-[#111111]">
          {selecionado.nome}
          {selecionado.codigo && (
            <span className="ml-2 text-[12px] text-[#7b7b78]">{selecionado.codigo}</span>
          )}
        </div>
      )}
      <Input
        type="text"
        value={busca}
        onChange={(e) => setBusca(e.target.value)}
        placeholder="Buscar produto no catálogo"
        aria-label="Buscar produto no catálogo"
        className="w-full bg-white border border-[#dedbd6] rounded-[4px] px-3 py-2 text-[14px] text-[#111111] focus:border-[#111111] focus:outline-none focus:ring-0"
      />
      {falha && <p className="mt-1 text-[12px] text-[#b42318]">{falha}</p>}
      <div
        role="listbox"
        aria-label="Produtos do catálogo"
        className="mt-1 max-h-[180px] overflow-y-auto rounded-[4px] border border-[#dedbd6] bg-white p-1"
      >
        {visiveis.length === 0 && !falha && (
          <p className="px-2 py-1.5 text-[12px] text-[#7b7b78]">Nenhum produto encontrado.</p>
        )}
        {visiveis.map((p) => {
          const kit = ehKitDegustacao(p);
          const ativo = selecionado?.id === p.id;
          return (
            <button
              key={p.id}
              type="button"
              role="option"
              aria-selected={ativo}
              data-kit={kit ? "true" : undefined}
              onClick={() => onEscolher(p)}
              className={`flex w-full items-start justify-between gap-2 rounded-md px-2 py-1.5 text-left text-[13px] ${
                kit
                  ? "border-l-[3px] border-[#b7791f] bg-[#fdf6e3] hover:bg-[#f8ecc8]"
                  : "hover:bg-[#f4f2ee]"
              } ${ativo ? "ring-1 ring-[#111111]" : ""}`}
            >
              <span className="min-w-0">
                {kit && (
                  <span className="mb-0.5 mr-1 inline-block rounded-full bg-[#b7791f] px-1.5 py-[1px] text-[10px] font-medium uppercase tracking-[0.4px] text-white">
                    Kit degustação
                  </span>
                )}
                <span className="text-[#111111]">{p.nome}</span>
              </span>
              {p.preco != null && (
                <span className="shrink-0 text-[12px] text-[#7b7b78]">
                  R$ {Number(p.preco).toFixed(2).replace(".", ",")}
                </span>
              )}
            </button>
          );
        })}
      </div>
    </div>
  );
}
