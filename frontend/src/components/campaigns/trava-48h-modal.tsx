"use client";

import { quandoCurto, type SaiDoDisparo } from "@/lib/trava-48h";

/**
 * Pergunta do "Iniciar" quando há leads na trava de 48 h (H117; o Rafael: "Sim, perguntar").
 * Mesmo desenho do modal de spam do detalhe do disparo.
 */
export function Trava48hModal({
  saem, ocupado, onSemEles, onMesmoAssim, onFechar,
}: {
  saem: SaiDoDisparo[];
  ocupado: boolean;
  onSemEles: () => void;
  onMesmoAssim: () => void;
  onFechar: () => void;
}) {
  const n = saem.length;
  return (
    <div
      className="fixed inset-0 bg-[#111111]/40 z-50 flex items-center justify-center p-4"
      onClick={() => { if (!ocupado) onFechar(); }}
    >
      <div
        role="dialog"
        aria-label="Leads que saem deste disparo"
        className="bg-white border border-[#dedbd6] rounded-[8px] w-full max-w-[560px] max-h-[80vh] overflow-hidden flex flex-col"
        onClick={(e) => e.stopPropagation()}
      >
        <div className="px-6 py-5 border-b border-[#dedbd6]">
          <h2 className="text-[20px] font-normal text-[#111111]" style={{ letterSpacing: "-0.4px" }}>
            {n} {n === 1 ? "lead sai deste disparo" : "leads saem deste disparo"}
          </h2>
          <p className="text-[13px] text-[#7b7b78] mt-1">
            Receberam mensagem automática do João nas últimas 48 h. A regra é no máximo 1 mensagem
            de marketing a cada 48 h.
          </p>
        </div>
        <ul className="overflow-auto flex-1 px-6 py-3 text-[13px] space-y-1">
          {saem.map((s) => (
            <li key={s.lead_id} className="flex gap-3">
              <span className="text-[#111111]">{s.nome ?? s.telefone}</span>
              <span className="text-[#7b7b78]">último toque {quandoCurto(s.ultimo_toque_em)}</span>
            </li>
          ))}
        </ul>
        <div className="px-6 py-4 border-t border-[#dedbd6] flex justify-end gap-2">
          <button
            type="button"
            onClick={onMesmoAssim}
            disabled={ocupado}
            className="border border-[#dedbd6] text-[#313130] px-[14px] py-2 rounded-[4px] text-[14px] disabled:opacity-50"
          >
            Enviar mesmo assim
          </button>
          <button
            type="button"
            onClick={onSemEles}
            disabled={ocupado}
            className="bg-[#111111] text-white px-[14px] py-2 rounded-[4px] text-[14px] disabled:opacity-50"
          >
            Iniciar sem eles
          </button>
        </div>
      </div>
    </div>
  );
}
