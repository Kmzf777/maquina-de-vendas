"use client";

import { Suspense, useEffect } from "react";
import { useRouter } from "next/navigation";
import { useAvisoJoao } from "@/hooks/use-aviso-joao";
import { TelaPendencia } from "./tela-pendencia";

/**
 * Aviso de tela inteira "João, leia" (S12; decisões H5, H27 a H31 e H35 do Rafael).
 *
 * Montado uma vez no shell autenticado. Enquanto o login tiver pergunta aberta, cobre o CRM
 * (tudo de uma vez, H31). Nunca impede de atender:
 * - fica na camada `z-40`, ABAIXO do pop-up de lead novo e do aviso de mensagem (`z-50`):
 *   o cartão do lead aparece por cima e o "Atender agora" dele libera o CRM;
 * - "Preciso atender um cliente" dá 15 minutos de CRM livre (licença guardada no navegador,
 *   vale em todas as abas); depois a tela volta.
 * - "Abrir a conversa" libera enquanto ele estiver naquela conversa (H70): o voltar do navegador
 *   ou o botão "Voltar às perguntas" reabre a tela na mesma pergunta.
 * Recolhido, nada fica fixo na tela (H9): só o título da aba lembra quantas faltam.
 */
export function AvisoJoao() {
  // `useSearchParams` (no hook) pede um Suspense em volta para o Next montar as páginas.
  return (
    <Suspense fallback={null}>
      <AvisoJoaoNaTela />
    </Suspense>
  );
}

function AvisoJoaoNaTela() {
  const { modo, atual, faltam, enviando, erro, ultima, responder, desfazer, atender, abrirConversa, voltarAsPerguntas, podeVoltar } =
    useAvisoJoao();
  const router = useRouter();

  const recolhido = modo === "faixa" && faltam > 0;
  useEffect(() => {
    if (!recolhido) return;
    const original = document.title;
    document.title = `(${faltam}) João, leia · ${original}`;
    return () => {
      document.title = original;
    };
  }, [recolhido, faltam]);

  function irParaConversa(leadId: string) {
    abrirConversa(leadId);
    router.push(`/conversas?lead_id=${encodeURIComponent(leadId)}`);
  }

  return (
    <>
      {modo === "cheio" && atual && (
        <div
          role="dialog"
          aria-modal="true"
          aria-label="João, leia"
          className="fixed inset-0 z-40 overflow-y-auto"
        >
          <TelaPendencia
            item={atual}
            faltam={faltam}
            enviando={enviando}
            erro={erro}
            onResponder={(v) => void responder(v)}
            onAtender={atender}
            onAbrirConversa={irParaConversa}
          />
        </div>
      )}
      {podeVoltar && (
        <button
          type="button"
          onClick={voltarAsPerguntas}
          className="fixed bottom-4 left-4 z-40 rounded-[10px] bg-[#ffd21f] px-4 py-3 text-[15px] font-black text-[#1c120b] shadow-lg"
        >
          Voltar às perguntas · faltam {faltam}
        </button>
      )}
      {ultima && (
        <div
          role="status"
          className="fixed bottom-4 left-1/2 z-40 flex -translate-x-1/2 items-center gap-4 rounded-[10px] bg-[#0f7a4a] px-4 py-3 text-[15px] font-bold text-white shadow-lg"
        >
          <span>{ultima.texto}</span>
          <button type="button" onClick={() => void desfazer()} className="underline underline-offset-4">
            Desfazer
          </button>
        </div>
      )}
    </>
  );
}
