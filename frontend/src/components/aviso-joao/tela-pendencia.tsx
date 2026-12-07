"use client";

import { LOST_REASONS, lostReasonLabel } from "@/lib/lost-reason";
import { opcoesDe, type TipoPendencia } from "@/lib/aviso-joao";
import type { ItemTela } from "@/lib/aviso-joao-servidor";

/**
 * Uma pendência do aviso "João, leia" (S12, H5): visualmente o oposto do CRM (fundo café
 * escuro, faixa amarela), nome do cliente enorme, contexto curto, uma pergunta, botões
 * grandes. Só desenha; quem grava é o componente de fora. Sem estimativa de tempo (H35).
 */

const TEXTOS: Record<TipoPendencia, { oque: string; pergunta: string }> = {
  segmento: { oque: "Defina o segmento", pergunta: "Esse cliente é o quê?" },
  venda: { oque: "Kit ou pedido?", pergunta: "Essa venda foi o quê?" },
  ja_chamado: { oque: "Para onde vai este card?", pergunta: "O que você faz com ele?" },
  mesma_pessoa: { oque: "Cadastro repetido", pergunta: "É a mesma pessoa?" },
  motivo_perda: { oque: "Card perdido sem motivo", pergunta: "Por que perdeu?" },
  confirma_optout: {
    oque: "Pediu para parar?",
    pergunta: "Esse cliente pediu para não receber mais mensagens?",
  },
};

const MOTIVOS = LOST_REASONS.map((r) => r.code);

function idCurto(id: string | null | undefined): string {
  return (id ?? "").slice(0, 8);
}

interface Props {
  item: ItemTela;
  faltam: number;
  enviando: boolean;
  erro: string | null;
  onResponder: (valor: string) => void;
  onAtender: () => void;
  onAbrirConversa: (leadId: string) => void;
}

export function TelaPendencia({ item, faltam, enviando, erro, onResponder, onAtender, onAbrirConversa }: Props) {
  const textos = TEXTOS[item.tipo];
  const ctx = item.contexto ?? {};
  const opcoes = opcoesDe(item.tipo, MOTIVOS).map((o) =>
    item.tipo === "motivo_perda" && o.valor !== "nao_sei" ? { ...o, rotulo: lostReasonLabel(o.valor) ?? o.rotulo } : o,
  );
  const descricaoAlvo =
    item.tipo === "venda" ? `venda ${idCurto(item.alvo_id)} · cliente ${idCurto(item.lead_id)}`
    : item.tipo === "ja_chamado" || item.tipo === "motivo_perda" ? `card ${idCurto(item.alvo_id)} · cliente ${idCurto(item.lead_id)}`
    : `cliente ${idCurto(item.lead_id)}`;

  return (
    <div className="flex min-h-full flex-col bg-[#1c120b] text-[#fff6dc]">
      <header className="flex items-baseline justify-between gap-3 bg-[#ffd21f] px-4 py-3 text-[#1c120b] md:px-8 md:py-4">
        <h1 className="text-[28px] font-black uppercase leading-none tracking-tight md:text-[44px]">João, leia</h1>
        <span className="whitespace-nowrap text-[14px] font-bold md:text-[16px]">
          Faltam {faltam}
        </span>
      </header>

      <div className="flex flex-1 flex-col gap-5 px-4 py-5 md:flex-row md:gap-10 md:px-10 md:py-8">
        <section className="flex flex-col gap-3 md:flex-[1.1]">
          <p className="m-0 text-[14px] font-bold uppercase tracking-wide text-[#ffd21f] md:text-[16px]">{textos.oque}</p>
          <div>
            <p data-testid="nome-cliente" className="m-0 break-words text-[44px] font-black leading-none text-white md:text-[64px]">
              {ctx.primeiro_nome || "Cliente"}
            </p>
            <span className="font-mono text-[13px] text-[#a8957e]">{descricaoAlvo}</span>
          </div>

          {ctx.linhas && ctx.linhas.length > 0 && (
            <div className="rounded-[10px] bg-[#2a1c12] px-4 py-3 text-[15px] leading-relaxed md:text-[17px]">
              {ctx.linhas.map((l, i) => (
                <p key={i} className="m-0">{l}</p>
              ))}
            </div>
          )}

          {item.tipo === "mesma_pessoa" && (
            <div className="rounded-[10px] border-2 border-dashed border-[#6b5a47] px-4 py-3">
              <p className="m-0 text-[13px] font-bold uppercase text-[#ffd21f]">O outro cadastro</p>
              <p className="m-0 text-[28px] font-black text-white">{ctx.outro?.primeiro_nome || "Cliente"}</p>
              <span className="font-mono text-[13px] text-[#a8957e]">cliente {idCurto(item.outro_lead_id)}</span>
              {(ctx.outro?.linhas ?? []).map((l, i) => (
                <p key={i} className="m-0 text-[15px]">{l}</p>
              ))}
            </div>
          )}

          <button
            type="button"
            onClick={() => onAbrirConversa(item.lead_id)}
            className="self-start text-[15px] font-semibold text-[#ffd21f] underline underline-offset-4"
          >
            Abrir a conversa
          </button>
        </section>

        <section className="flex flex-col gap-3 md:flex-1 md:justify-center">
          <p className="m-0 text-[22px] font-extrabold text-white md:text-[28px]">{textos.pergunta}</p>
          <div data-testid="respostas" className="grid gap-3 md:grid-cols-2">
            {opcoes.map((o) => {
              const naoSei = o.valor === "nao_sei";
              const sugerido = ctx.sugestao === o.valor;
              return (
                <button
                  key={o.valor}
                  type="button"
                  disabled={enviando}
                  data-sugerido={sugerido ? "sim" : undefined}
                  onClick={() => onResponder(o.valor)}
                  className={
                    naoSei
                      ? "rounded-[12px] border-2 border-dashed border-[#6b5a47] px-4 py-3 text-[16px] font-semibold text-[#fff6dc] disabled:opacity-50 md:col-span-2"
                      : `rounded-[12px] px-4 py-5 text-[20px] font-extrabold text-[#1c120b] disabled:opacity-50 ${
                          sugerido ? "bg-[#ffd21f] outline outline-[3px] outline-white" : "bg-[#fff6dc] hover:bg-white"
                        }`
                  }
                >
                  {o.rotulo}
                </button>
              );
            })}
          </div>
          {ctx.sugestao && (
            <p className="m-0 text-[13px] text-[#a8957e]">Em amarelo: o palpite do sistema.</p>
          )}
          {erro && (
            <p role="alert" className="m-0 rounded-[8px] bg-[#7a1f12] px-3 py-2 text-[15px] font-semibold text-white">
              {erro}
            </p>
          )}
        </section>
      </div>

      <footer className="flex flex-wrap items-center justify-between gap-3 border-t border-[#3a2a1c] px-4 py-3 md:px-8">
        <span className="text-[13px] text-[#a8957e]">Aparece só para você. Cada resposta fica gravada com o seu nome.</span>
        <button
          type="button"
          onClick={onAtender}
          className="rounded-[10px] bg-[#fff6dc] px-4 py-2 text-[15px] font-bold text-[#1c120b] hover:bg-white"
        >
          Preciso atender um cliente
        </button>
      </footer>
    </div>
  );
}
