"use client";

import { useState } from "react";
import { createPortal } from "react-dom";
import { useRouter } from "next/navigation";
import { useRepassesPendentes } from "@/hooks/use-repasses-pendentes";
import { haQuanto, rotuloMotivo, rotuloSegmento, type RepassePendente } from "@/lib/repasse-popup";

/**
 * Pop-up de repasse (E24/E27, 05/12/2026): avisa o vendedor na hora em que um lead é
 * repassado a ele, para começar a atender o mais rápido possível.
 *
 * NÃO é janela modal e nunca puxa o foco. O pop-up de SLA antigo abria sozinho por cima do
 * chat, roubava o foco, e uma tabela colada para um cliente saiu para outro. Aqui são
 * cartões no canto, que só agem por clique.
 *
 * O contador "N esperando atendimento" NÃO flutua (H1a, 07/12/2026): fixo no alto ele cobria
 * o nome do lead e os botões do cabeçalho da conversa. Ele é desenhado dentro de `contadorEm`,
 * a faixa que o shell reserva no fluxo do layout, acima do conteúdo. Sem ninguém esperando a
 * faixa fica vazia e a tela é a de sempre.
 */
export function RepassePopup({ contadorEm }: { contadorEm?: HTMLElement | null } = {}) {
  const { popups, esperando, fora, mostrarResumo, recebeRepasse, agoraMs, permissao, adiar, reconhecerResumo, pedirPermissao } =
    useRepassesPendentes();
  const router = useRouter();
  const [listaAberta, setListaAberta] = useState(false);
  const [faixaFechada, setFaixaFechada] = useState(false);

  const mostrarFaixa = recebeRepasse && permissao === "default" && !faixaFechada;
  if (popups.length === 0 && esperando.length === 0 && !mostrarResumo && !mostrarFaixa) return null;

  function atender(repasse: RepassePendente) {
    adiar(repasse.id); // sai do pop-up; fica na lista até um humano responder
    setListaAberta(false);
    router.push(`/conversas?lead_id=${repasse.lead_id}`);
  }

  // Faixa do contador: ocupa lugar no layout (32 px), não cobre nada. Só a lista, que abre por
  // clique, sobrepõe o conteúdo logo abaixo dela.
  const contador =
    esperando.length > 0 ? (
      <div className="relative flex h-8 flex-shrink-0 items-center justify-center border-b border-[#dedbd6] bg-[#f0ede8]">
        <button
          type="button"
          aria-expanded={listaAberta}
          onClick={() => setListaAberta((aberta) => !aberta)}
          className="flex items-center gap-1.5 rounded-full border border-[#dedbd6] bg-[#faf9f6] px-3 py-0.5 text-[12px] font-medium text-[#111111] hover:bg-white"
        >
          <span aria-hidden className="h-1.5 w-1.5 rounded-full bg-[#ff5600]" />
          {esperando.length} esperando atendimento
        </button>
        {listaAberta && (
          <ul className="absolute left-1/2 top-full z-50 mt-1 max-h-[60vh] w-[320px] max-w-[calc(100vw-1.5rem)] -translate-x-1/2 overflow-auto rounded-[10px] border border-[#dedbd6] bg-[#faf9f6] p-1 shadow-[0_16px_40px_-18px_rgba(17,17,17,0.45)]">
            {esperando.map((r) => (
              <li key={r.id}>
                <button
                  type="button"
                  onClick={() => atender(r)}
                  aria-label={`Atender ${r.primeiro_nome}`}
                  className="flex w-full items-baseline justify-between gap-2 rounded-[6px] px-3 py-2 text-left hover:bg-white"
                >
                  <span className="min-w-0">
                    <span className="block truncate text-[13px] font-medium text-[#111111]">{r.primeiro_nome}</span>
                    <span className="block truncate text-[12px] text-[#7b7b78]">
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
      </div>
    ) : null;

  return (
    <>
      {/* Cartões: canto superior direito (o aviso de mensagem nova fica embaixo). */}
      <div
        aria-live="polite"
        className="fixed top-16 right-3 z-50 flex w-[340px] max-w-[calc(100vw-1.5rem)] flex-col gap-2 pointer-events-none md:top-3"
      >
        {mostrarFaixa && (
          <div className="pointer-events-auto flex items-center gap-2 rounded-[8px] border border-[#dedbd6] bg-[#faf9f6] px-3 py-2 shadow-sm">
            <p className="flex-1 text-[12px] leading-snug text-[#313130]">
              Receba o aviso de lead novo mesmo com o CRM em outra aba.
            </p>
            <button
              type="button"
              onClick={pedirPermissao}
              aria-label="Ativar avisos de lead novo"
              className="rounded-[4px] bg-[#111111] px-2.5 py-1 text-[12px] font-medium text-white hover:bg-[#313130]"
            >
              Ativar
            </button>
            <button
              type="button"
              onClick={() => setFaixaFechada(true)}
              className="text-[12px] text-[#7b7b78] hover:text-[#111111]"
            >
              Agora não
            </button>
          </div>
        )}

        {popups.map((r) => (
          <div
            key={r.id}
            role="status"
            className="pointer-events-auto overflow-hidden rounded-[10px] border border-[#dedbd6] bg-[#faf9f6] shadow-[0_16px_40px_-18px_rgba(17,17,17,0.45)]"
          >
            <div aria-hidden className="h-[3px] w-full bg-[#ff5600]" />
            <div className="px-4 py-3">
              <div className="flex items-baseline justify-between gap-2">
                <p className="text-[11px] font-medium uppercase tracking-wide text-[#ff5600]">
                  {r.meu ? "Lead novo para você" : `Lead novo para ${r.vendedor ?? "o vendedor"}`}
                </p>
                <span className="text-[11px] text-[#7b7b78]">{haQuanto(agoraMs - new Date(r.occurred_at).getTime())}</span>
              </div>
              <p className="mt-1 text-[16px] font-semibold leading-snug text-[#111111]">{r.primeiro_nome}</p>
              <p className="text-[13px] text-[#313130]">
                {rotuloSegmento(r.segmento)} · {rotuloMotivo(r.motivo_codigo, r.qualificado_regra)}
              </p>
              <p className="mt-1.5 line-clamp-3 break-words text-[13px] leading-snug text-[#7b7b78]">
                {r.resumo ?? "Sem qualificação, abordar direto."}
              </p>
              <div className="mt-3 flex gap-2">
                <button
                  type="button"
                  onClick={() => atender(r)}
                  className="flex-1 rounded-[6px] bg-[#111111] px-3 py-2 text-[13px] font-medium text-white hover:bg-[#313130]"
                >
                  Atender agora
                </button>
                <button
                  type="button"
                  onClick={() => adiar(r.id)}
                  className="rounded-[6px] border border-[#dedbd6] px-3 py-2 text-[13px] text-[#313130] hover:bg-white"
                >
                  Depois
                </button>
              </div>
            </div>
          </div>
        ))}

        {mostrarResumo && (
          <div
            role="status"
            className="pointer-events-auto rounded-[10px] border border-[#dedbd6] bg-[#faf9f6] px-4 py-3 shadow-[0_16px_40px_-18px_rgba(17,17,17,0.45)]"
          >
            <p className="text-[14px] font-semibold text-[#111111]">
              {fora === 1 ? "1 lead chegou fora do horário" : `${fora} leads chegaram fora do horário`}
            </p>
            <p className="mt-0.5 text-[13px] text-[#7b7b78]">Estão esperando o primeiro contato.</p>
            <div className="mt-3 flex gap-2">
              <button
                type="button"
                onClick={() => {
                  reconhecerResumo();
                  setListaAberta(true);
                }}
                className="flex-1 rounded-[6px] bg-[#111111] px-3 py-2 text-[13px] font-medium text-white hover:bg-[#313130]"
              >
                Ver lista
              </button>
              <button
                type="button"
                onClick={reconhecerResumo}
                className="rounded-[6px] border border-[#dedbd6] px-3 py-2 text-[13px] text-[#313130] hover:bg-white"
              >
                Depois
              </button>
            </div>
          </div>
        )}
      </div>

      {contadorEm === undefined ? contador : contadorEm ? createPortal(contador, contadorEm) : null}
    </>
  );
}
