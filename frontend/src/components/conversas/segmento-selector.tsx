"use client";

import { useEffect, useRef, useState } from "react";

/**
 * Seletor de segmento no cabeçalho da conversa (S5, M4). Quatro opções; brinde NÃO é segmento
 * (A2/R4): conta como Private Label, e a dica diz isso.
 */
export const OPCOES_SEGMENTO = [
  { key: "atacado", label: "Atacado", cor: "#5b8aad" },
  { key: "private_label", label: "Private Label", cor: "#8b6bab" },
  { key: "consumo", label: "Consumo", cor: "#ad9c4a" },
  { key: "exportacao", label: "Exportação", cor: "#5aad65" },
] as const;

export interface SegmentoSelectorProps {
  segmento: string | null;
  fonte?: string | null;
  por?: string | null;
  ocupado?: boolean;
  onEscolher: (segmento: string) => void;
}

export function SegmentoSelector({ segmento, fonte, por, ocupado, onEscolher }: SegmentoSelectorProps) {
  const [aberto, setAberto] = useState(false);
  const ref = useRef<HTMLDivElement>(null);
  const botaoRef = useRef<HTMLButtonElement>(null);
  const atual = OPCOES_SEGMENTO.find((o) => o.key === segmento);

  useEffect(() => {
    if (!aberto) return;
    function fora(e: Event) {
      if (ref.current && !ref.current.contains(e.target as Node)) setAberto(false);
    }
    function tecla(e: KeyboardEvent) {
      if (e.key !== "Escape") return;
      setAberto(false);
      botaoRef.current?.focus();
    }
    // S13 (H11): Esc não fechava. O clique fora é ouvido na captura para fechar mesmo
    // quando o elemento clicado segura o evento antes de ele subir ao documento.
    document.addEventListener("pointerdown", fora, true);
    document.addEventListener("keydown", tecla);
    return () => {
      document.removeEventListener("pointerdown", fora, true);
      document.removeEventListener("keydown", tecla);
    };
  }, [aberto]);

  const dica =
    fonte === "manual"
      ? `Segmento definido à mão${por ? ` por ${por}` : ""}. Toque para trocar.`
      : "Segmento dado pelo sistema. Toque para corrigir.";

  return (
    <div className="relative flex-shrink-0" ref={ref}>
      <button
        ref={botaoRef}
        type="button"
        onClick={() => setAberto((v) => !v)}
        disabled={ocupado}
        aria-label="Segmento do lead"
        aria-haspopup="menu"
        aria-expanded={aberto}
        title={dica}
        className={`inline-flex items-center gap-1.5 rounded-[4px] border border-[#dedbd6] bg-[#faf9f6] px-2.5 py-1 text-xs font-medium text-[#111111] transition-colors hover:bg-[#dedbd6]/60 ${
          ocupado ? "opacity-60 cursor-not-allowed" : ""
        }`}
      >
        <span
          className="inline-block h-2 w-2 rounded-full flex-shrink-0"
          style={{ backgroundColor: atual?.cor ?? "#8a8a80" }}
          aria-hidden
        />
        {atual?.label ?? "A definir"}
        {fonte === "manual" && <span className="text-[10px] text-[#7b7b78]" aria-hidden>✎</span>}
      </button>

      {aberto && (
        <div role="menu" className="absolute right-0 top-full mt-1 w-52 bg-white border border-[#dedbd6] rounded-[8px] shadow-lg py-1 z-50">
          {OPCOES_SEGMENTO.map((o) => (
            <button
              key={o.key}
              type="button"
              role="menuitem"
              onClick={() => {
                setAberto(false);
                onEscolher(o.key);
              }}
              className={`w-full px-4 py-2 text-[13px] text-left hover:bg-[#f5f3f0] ${
                o.key === segmento ? "font-medium text-[#111111]" : "text-[#313130]"
              }`}
            >
              {o.label}
            </button>
          ))}
          <p className="border-t border-[#dedbd6] mt-1 px-4 py-2 text-[11px] text-[#7b7b78]">
            Brinde? Use Private Label.
          </p>
        </div>
      )}
    </div>
  );
}
