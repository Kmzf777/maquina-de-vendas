"use client";

import { useRouter } from "next/navigation";
import { useEnviosComErro } from "@/hooks/use-envios-com-erro";
import { montarCartao, rotuloTipo } from "@/lib/erro-envio";
import { haQuanto } from "@/lib/repasse-popup";

/**
 * Pop-up de envio com erro (H83, 08/12/2026): avisa o vendedor quando uma mensagem, áudio,
 * foto ou modelo que ele mandou não foi entregue, para o cliente não ficar sem resposta.
 *
 * Alto da tela, ao centro, vermelho: diferente do cartão laranja de lead novo (canto direito)
 * e do aviso "João, leia" (embaixo, z-40). NÃO é modal e nunca puxa o foco (o pop-up de SLA
 * antigo roubava o foco e uma tabela saiu para o cliente errado). Some quando o vendedor
 * reenvia na mesma conversa (a rota não devolve mais) ou com "Ok, vi".
 */
export function ErroEnvioPopup() {
  const { envios, papel, dispensados, agoraMs, dispensar } = useEnviosComErro();
  const router = useRouter();
  const cartao = montarCartao(envios, dispensados, papel);
  if (cartao.total === 0) return null;

  const todosIds = envios.filter((e) => !dispensados.has(e.id)).map((e) => e.id);

  return (
    <div
      aria-live="assertive"
      className="pointer-events-none fixed left-1/2 top-16 z-50 w-[380px] max-w-[calc(100vw-1.5rem)] -translate-x-1/2 md:top-3"
    >
      <div
        role="alert"
        className="pointer-events-auto overflow-hidden rounded-[10px] border border-[#e8b4ae] bg-[#fdf3f2] shadow-[0_16px_40px_-18px_rgba(17,17,17,0.45)]"
      >
        <div aria-hidden className="h-[3px] w-full bg-[#c41c1c]" />
        <div className="px-4 py-3">
          <p className="text-[15px] font-semibold leading-snug text-[#c41c1c]">{cartao.titulo}</p>
          {cartao.motivoComum && (
            <p className="mt-0.5 text-[13px] leading-snug text-[#313130]">{cartao.motivoComum}</p>
          )}
          <ul className="mt-2 flex flex-col gap-2">
            {cartao.itens.map((e) => (
              <li key={e.id} className="flex items-start justify-between gap-3 border-t border-[#f0d4d0] pt-2 first:border-t-0 first:pt-0">
                <div className="min-w-0">
                  <p className="text-[14px] leading-snug text-[#111111]">
                    <span className="font-semibold">{e.primeiro_nome}</span>
                    <span className="text-[#7b7b78]"> · {rotuloTipo(e.tipo)} · </span>
                    <span className="text-[12px] text-[#7b7b78]">{haQuanto(agoraMs - Date.parse(e.created_at))}</span>
                  </p>
                  {!cartao.motivoComum && (
                    <p className="text-[13px] leading-snug text-[#313130]">{e.motivo}</p>
                  )}
                </div>
                <button
                  type="button"
                  onClick={() => router.push(`/conversas?lead_id=${e.lead_id}`)}
                  className="shrink-0 rounded-[6px] bg-[#111111] px-2.5 py-1.5 text-[12px] font-medium text-white hover:bg-[#313130]"
                >
                  Abrir conversa
                </button>
              </li>
            ))}
          </ul>
          {cartao.restante > 0 && (
            <p className="mt-2 text-[12px] text-[#7b7b78]">e mais {cartao.restante}</p>
          )}
          <div className="mt-3 flex justify-end">
            <button
              type="button"
              onClick={() => dispensar(todosIds)}
              className="rounded-[6px] border border-[#dedbd6] bg-white px-3 py-1.5 text-[13px] text-[#313130] hover:bg-[#faf9f6]"
            >
              Ok, vi
            </button>
          </div>
        </div>
      </div>
    </div>
  );
}
