import Link from "next/link";
import type { ItemLista } from "@/lib/pesquisas";

/** Peças comuns das telas de pesquisa (S17): /pesquisas e a aba NPS do /trafego. */

export const cartao = "bg-white border border-[#dedbd6] rounded-[8px] p-4";
export const titulo = "text-[13px] uppercase tracking-[0.6px] text-[#313130] mb-3";
const rotuloNumero = "text-[12px] text-[#7b7b78]";
const numero = "text-[22px] text-[#111111] tabular-nums";

export function pct(v: number | null): string {
  return v === null ? "—" : `${Math.round(v * 100)}%`;
}

export function dataBr(iso: string): string {
  const [a, m, d] = iso.split("-");
  return a && m && d ? `${d}/${m}/${a}` : iso;
}

export function Numero({ rotulo, valor }: { rotulo: string; valor: string | number }) {
  return (
    <div>
      <div className={numero}>{valor}</div>
      <div className={rotuloNumero}>{rotulo}</div>
    </div>
  );
}

export function AvisoPoucas() {
  return <p className="text-[12px] text-[#7b7b78] mt-3">Poucas respostas: indício, não medida.</p>;
}

export function Vazio({ texto = "Nenhuma pesquisa enviada no período." }: { texto?: string }) {
  return <p className="text-[13px] text-[#7b7b78]">{texto}</p>;
}

export function Lista({ nome, itens, vazio }: { nome: string; itens: ItemLista[]; vazio: string }) {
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

export function Barras({ itens }: { itens: Array<{ chave: string; rotulo: string; n: number }> }) {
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
