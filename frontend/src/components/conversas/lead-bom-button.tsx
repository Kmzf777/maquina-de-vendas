"use client";

/** Botão "Lead bom" (S5, M1): um toque marca; desmarcar pede confirmação. */
export interface LeadBomButtonProps {
  marcado: boolean;
  por?: string | null;
  em?: string | null;
  ocupado?: boolean;
  onAlternar: (marcado: boolean) => void;
}

function quando(em?: string | null): string {
  if (!em) return "";
  const d = new Date(em);
  return Number.isNaN(d.getTime())
    ? ""
    : ` em ${d.toLocaleString("pt-BR", { day: "2-digit", month: "2-digit", hour: "2-digit", minute: "2-digit" })}`;
}

export function LeadBomButton({ marcado, por, em, ocupado, onAlternar }: LeadBomButtonProps) {
  const dica = marcado
    ? `Lead bom — marcado${por ? ` por ${por}` : ""}${quando(em)}. Toque para desmarcar.`
    : "Marcar como lead bom";

  function clicar() {
    if (marcado && !window.confirm("Desmarcar este lead como lead bom?")) return;
    onAlternar(!marcado);
  }

  return (
    <button
      type="button"
      onClick={clicar}
      disabled={ocupado}
      aria-label="Lead bom"
      aria-pressed={marcado}
      title={dica}
      className={`inline-flex items-center gap-1.5 rounded-[4px] border px-2.5 py-1 text-xs font-medium transition-colors flex-shrink-0 ${
        marcado
          ? "border-[#d4a017] bg-[#fdf3d0] text-[#7a5a00] hover:bg-[#fbe9a8]"
          : "border-[#dedbd6] bg-[#faf9f6] text-[#111111] hover:bg-[#dedbd6]/60"
      } ${ocupado ? "opacity-60 cursor-not-allowed" : ""}`}
    >
      <svg
        className="w-4 h-4 flex-shrink-0"
        viewBox="0 0 24 24"
        fill={marcado ? "#d4a017" : "none"}
        stroke={marcado ? "#d4a017" : "currentColor"}
        strokeWidth={1.5}
        aria-hidden
      >
        <path
          strokeLinecap="round"
          strokeLinejoin="round"
          d="M11.48 3.5a.56.56 0 0 1 1.04 0l2.12 5.11a.56.56 0 0 0 .48.35l5.52.44c.5.04.7.66.32.99l-4.2 3.6a.56.56 0 0 0-.19.56l1.29 5.38a.56.56 0 0 1-.84.61l-4.73-2.88a.56.56 0 0 0-.58 0l-4.73 2.88a.56.56 0 0 1-.84-.6l1.29-5.39a.56.56 0 0 0-.18-.56l-4.2-3.6a.56.56 0 0 1 .32-.99l5.52-.44a.56.56 0 0 0 .47-.35L11.48 3.5Z"
        />
      </svg>
      <span className="hidden @xl:inline">Lead bom</span>
    </button>
  );
}
