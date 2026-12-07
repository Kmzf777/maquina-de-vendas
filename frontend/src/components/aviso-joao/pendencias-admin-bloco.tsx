"use client";

import { useEffect, useState } from "react";
import type { TipoPendencia } from "@/lib/aviso-joao";
import type { Resumo } from "@/lib/aviso-joao-servidor";

/**
 * Bloco do Dashboard, só para administrador (S12, H31 resposta 14 A): quanto o João já
 * respondeu do aviso "João, leia". Filho de `AvisosDoTopo`: ocupa lugar na página, nunca
 * flutua, e devolve `null` quando não tem o que dizer (vendedor recebe 403 da rota).
 */

const NOME_TIPO: Record<TipoPendencia, string> = {
  segmento: "Segmento do cliente",
  venda: "Kit, pedido ou venda real",
  ja_chamado: "Card parado em \"Já chamado\"",
  mesma_pessoa: "Cadastro repetido",
  motivo_perda: "Motivo da perda",
  confirma_optout: "Pediu para parar",
};

function quando(iso: string | null): string {
  if (!iso) return "";
  return new Date(iso).toLocaleString("pt-BR", {
    timeZone: "America/Sao_Paulo", day: "2-digit", month: "2-digit", hour: "2-digit", minute: "2-digit",
  });
}

export function PendenciasAdminBloco() {
  const [resumo, setResumo] = useState<Resumo | null>(null);
  const [erro, setErro] = useState<string | null>(null);
  // Cada desfazer pede uma releitura.
  const [versao, setVersao] = useState(0);

  useEffect(() => {
    let ativo = true;
    fetch("/api/me/pendencias/resumo", { cache: "no-store" })
      .then((res) => (res.ok ? (res.json() as Promise<Resumo>) : null))
      .then((corpo) => {
        if (ativo && corpo) setResumo(corpo);
      })
      .catch(() => {
        // sem resumo, sem bloco
      });
    return () => {
      ativo = false;
    };
  }, [versao]);

  async function desfazer(id: string) {
    setErro(null);
    try {
      const res = await fetch(`/api/me/pendencias/${encodeURIComponent(id)}/desfazer`, { method: "POST" });
      if (!res.ok) setErro("Não deu para desfazer agora.");
    } catch {
      setErro("Sem conexão.");
    }
    setVersao((v) => v + 1);
  }

  if (!resumo || resumo.total === 0) return null;

  const tipos = Object.entries(resumo.por_tipo) as [TipoPendencia, NonNullable<Resumo["por_tipo"][TipoPendencia]>][];

  return (
    <section className="rounded-[10px] border border-[#dedbd6] bg-white p-4">
      <h2 className="m-0 text-[15px] font-semibold text-[#111111]">
        Aviso &quot;João, leia&quot;: faltam {resumo.faltam} de {resumo.total}
      </h2>
      <p className="mt-1 text-[12px] leading-snug text-[#7b7b78]">
        Perguntas que só o João sabe responder (segmento, kit ou pedido, cadastros repetidos…).
        Enquanto faltar alguma, a tela dele abre nelas. {resumo.resolvidas} respondidas ·{" "}
        {resumo.nao_sei} em &quot;não sei&quot; (voltam em 7 dias) · {resumo.caducaram} resolvidas por outro caminho.
      </p>

      <ul className="mt-3 space-y-1 text-[13px] text-[#313130]">
        {tipos.map(([tipo, c]) => (
          <li key={tipo} className="flex justify-between gap-2">
            <span>{NOME_TIPO[tipo] ?? tipo}</span>
            <span className="tabular-nums text-[#7b7b78]">
              faltam {c.faltam} de {c.total}
            </span>
          </li>
        ))}
      </ul>

      {resumo.ultimas.length > 0 && (
        <div className="mt-3 border-t border-[#efede9] pt-2">
          <p className="m-0 text-[12px] font-medium text-[#7b7b78]">Últimas respostas</p>
          <ul className="mt-1 space-y-1">
            {resumo.ultimas.map((u) => (
              <li key={u.id} className="flex items-center justify-between gap-2 text-[13px] text-[#313130]">
                <span className="min-w-0 truncate">
                  {u.primeiro_nome}: <strong>{u.rotulo}</strong>
                  <span className="ml-1 text-[11px] text-[#9a9894]">{quando(u.respondida_em)}</span>
                </span>
                <button
                  type="button"
                  onClick={() => void desfazer(u.id)}
                  className="shrink-0 text-[12px] text-[#ff5600] hover:underline"
                >
                  Desfazer
                </button>
              </li>
            ))}
          </ul>
        </div>
      )}
      {erro && <p role="alert" className="mt-2 text-[12px] text-[#b42318]">{erro}</p>}
    </section>
  );
}
