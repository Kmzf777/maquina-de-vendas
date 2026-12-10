"use client";

import { useRouter } from "next/navigation";
import { haQuanto, rotuloMotivo, rotuloSegmento, type RepassePendente } from "@/lib/repasse-popup";
import { abrirListaDeEsperando, useRepassesEsperando } from "@/lib/repasses-store";

/**
 * Bloco "N esperando atendimento" da coluna de conversas (H1a).
 *
 * Palavra do Rafael em 06/12/2026, ao ver o contador flutuando no alto da tela com a lista
 * por cima da conversa: "isso não deve ficar fixado, não entendi do que se trata e deve ficar
 * em alguma seção ou bloco de alguma página". Por isso: mora DENTRO da coluna, logo acima das
 * abas; diz numa linha o que é; e a lista abre dentro do próprio bloco, sem cobrir nada.
 *
 * Só lê a lista que o pop-up do shell publica (`repasses-store`): não consulta nada.
 *
 * H10 (07/12/2026): o mesmo bloco vai também no Dashboard (`variante="painel"`, sem a margem
 * lateral da coluna). Aberto num lugar, abre no outro: o estado é um só.
 */
export interface AtalhoDoBloco {
  rotulo: string;
  href: string;
}

interface Props {
  /** "coluna": dentro da lista de conversas. "painel": numa página larga (Dashboard). */
  variante?: "coluna" | "painel";
  /**
   * Link no pé do bloco. Previsto para "Abrir a fila do dia" quando a fila existir; hoje
   * ninguém passa, e sem ele o bloco não desenha link nenhum.
   */
  atalho?: AtalhoDoBloco;
}

export function RepassesEsperandoBloco({ variante = "coluna", atalho }: Props = {}) {
  const { esperando, agoraMs, aberta } = useRepassesEsperando();
  if (esperando.length === 0) return null;
  return <Bloco esperando={esperando} agoraMs={agoraMs} aberta={aberta} variante={variante} atalho={atalho} />;
}

function Bloco({
  esperando, agoraMs, aberta, variante, atalho,
}: { esperando: RepassePendente[]; agoraMs: number; aberta: boolean } & Required<Pick<Props, "variante">> & Pick<Props, "atalho">) {
  const router = useRouter();
  const margem = variante === "coluna" ? "mx-3 mb-2 " : "";

  return (
    <section className={`${margem}rounded-[6px] border border-[#dedbd6] bg-white`}>
      <button
        type="button"
        aria-expanded={aberta}
        onClick={() => abrirListaDeEsperando(!aberta)}
        className="flex w-full items-start gap-2 px-3 py-2 text-left"
      >
        <span aria-hidden className="mt-[5px] h-2 w-2 flex-shrink-0 rounded-full bg-[#ff5600]" />
        <span className="min-w-0 flex-1">
          <span className="block text-[13px] font-semibold text-[#111111]">
            {esperando.length} esperando atendimento
          </span>
          <span className="block text-[11px] leading-snug text-[#7b7b78]">
            Leads repassados ao vendedor que ainda não foram atendidos.
          </span>
        </span>
        <svg
          aria-hidden
          className={`mt-1 h-3.5 w-3.5 flex-shrink-0 text-[#7b7b78] transition-transform ${aberta ? "rotate-180" : ""}`}
          fill="none" stroke="currentColor" viewBox="0 0 24 24" strokeWidth={2}
        >
          <path strokeLinecap="round" strokeLinejoin="round" d="M19.5 8.25l-7.5 7.5-7.5-7.5" />
        </svg>
      </button>

      {aberta && (
        <ul className="max-h-[38vh] overflow-y-auto border-t border-[#dedbd6] p-1">
          {esperando.map((r) => (
            <li key={r.id}>
              <button
                type="button"
                onClick={() => router.push(`/conversas?lead_id=${r.lead_id}`)}
                aria-label={`Atender ${r.primeiro_nome}`}
                className="flex w-full items-baseline justify-between gap-2 rounded-[4px] px-2 py-1.5 text-left hover:bg-[#f0ede8]"
              >
                <span className="min-w-0">
                  <span className="block truncate text-[13px] font-medium text-[#111111]">{r.primeiro_nome}</span>
                  <span className="block text-[11px] leading-snug text-[#7b7b78]">
                    {rotuloSegmento(r.segmento)} · {rotuloMotivo(r.motivo_codigo, r.qualificado_regra)}
                  </span>
                </span>
                <span className="flex-shrink-0 text-[11px] text-[#7b7b78]">
                  {haQuanto(agoraMs - new Date(r.occurred_at).getTime())}
                </span>
              </button>
            </li>
          ))}
        </ul>
      )}

      {atalho && (
        <a
          href={atalho.href}
          className="block border-t border-[#dedbd6] px-3 py-2 text-[12px] font-medium text-[#111111] hover:bg-[#f0ede8]"
        >
          {atalho.rotulo}
        </a>
      )}
    </section>
  );
}
