"use client";

import { useState } from "react";
import { diaEmSaoPaulo, somarDias, type ItemFila } from "@/lib/fila-do-dia";
import { LOST_REASONS, validateLostReason, type LostReasonCode } from "@/lib/lost-reason";
import { encerrarItem, registrarAdiamento, registrarNaoAtendeu } from "@/components/fila-do-dia/acoes-cliente";

/**
 * Caixa dos botões da fila do dia (fatia 2, H2): "Adiar", "Liguei" e "Encerrar".
 * "Liguei" pergunta o que aconteceu e cai em uma das outras duas, ou em "não atendeu".
 */

export type ModoAcao = "adiar" | "liguei" | "encerrar";

const botaoCheio =
  "inline-flex items-center justify-center bg-[#111111] text-white px-[14px] py-2 rounded-[4px] text-[14px] min-h-[40px] disabled:opacity-40 disabled:cursor-not-allowed";
const botaoVazado =
  "inline-flex items-center justify-center border border-[#dedbd6] text-[#313130] px-[14px] py-2 rounded-[4px] text-[14px] min-h-[40px] hover:border-[#111111] transition-colors disabled:opacity-40";
const campo =
  "w-full bg-white border border-[#dedbd6] rounded-[6px] px-3 py-2 text-[14px] focus:border-[#111111] focus:outline-none";

/** Próxima segunda-feira depois de `dia` (para o atalho "Próxima segunda"). */
function proximaSegunda(dia: string): string {
  const semana = new Date(`${dia}T12:00:00Z`).getUTCDay();
  return somarDias(dia, ((8 - semana) % 7) || 7);
}

export function AcaoDialog({
  item, modoInicial, agora, onFechar, onFeito,
}: {
  item: ItemFila;
  modoInicial: ModoAcao;
  agora: Date;
  onFechar: () => void;
  /** Gravou: o item sai da lista. */
  onFeito: () => void;
}) {
  const [modo, setModo] = useState<ModoAcao>(modoInicial);
  const [porLigacao, setPorLigacao] = useState(false);
  const [dia, setDia] = useState("");
  const [nota, setNota] = useState("");
  const [motivo, setMotivo] = useState("");
  const [concorrente, setConcorrente] = useState("");
  const [enviando, setEnviando] = useState(false);
  const [erro, setErro] = useState<string | null>(null);

  const nome = item.nome ?? "lead sem nome";
  const hoje = diaEmSaoPaulo(agora);
  const amanha = somarDias(hoje, 1);
  const titulo = modo === "adiar" ? "Adiar" : modo === "encerrar" ? "Encerrar" : "Liguei para";
  const idTitulo = `acao-fila-${item.lead_id}`;

  async function executar(acao: () => Promise<void>) {
    setEnviando(true);
    setErro(null);
    try {
      await acao();
      onFeito();
    } catch (e) {
      setErro(e instanceof Error && e.message ? e.message : "Não consegui gravar agora. Tente de novo.");
      setEnviando(false);
    }
  }

  const motivoValido = validateLostReason(motivo, concorrente) === null;

  return (
    <div className="fixed inset-0 z-50 flex items-end md:items-center justify-center bg-black/40 p-0 md:p-4" onClick={onFechar}>
      <div
        role="dialog"
        aria-modal="true"
        aria-labelledby={idTitulo}
        className="bg-white w-full md:max-w-md rounded-t-[12px] md:rounded-[8px] border border-[#dedbd6] p-5 max-h-[90vh] overflow-y-auto"
        onClick={(e) => e.stopPropagation()}
      >
        <h2 id={idTitulo} className="text-[18px] font-normal text-[#111111] mb-1">
          {titulo} <span className="text-[#7b7b78]">{nome}</span>
        </h2>

        {modo === "liguei" && (
          <div className="mt-4 flex flex-col gap-2">
            <p className="text-[13px] text-[#7b7b78] mb-1">O que aconteceu na ligação?</p>
            <button type="button" className={botaoVazado} disabled={enviando}
              onClick={() => { setPorLigacao(true); setModo("adiar"); }}>
              Falei com ele e marcamos retorno
            </button>
            <button type="button" className={botaoVazado} disabled={enviando}
              onClick={() => executar(() => registrarNaoAtendeu({ item }))}>
              Não atendeu (volta em 2 dias úteis)
            </button>
            <button type="button" className={botaoVazado} disabled={enviando}
              onClick={() => { setPorLigacao(true); setModo("encerrar"); }}>
              Não quer comprar
            </button>
          </div>
        )}

        {modo === "adiar" && (
          <form
            className="mt-4 space-y-3"
            onSubmit={(e) => {
              e.preventDefault();
              if (!dia) return;
              void executar(() => registrarAdiamento({ item, retornarDia: dia, nota, porLigacao }));
            }}
          >
            <p className="text-[13px] text-[#7b7b78]">O item some da fila e volta no começo do expediente do dia escolhido.</p>
            <div className="flex flex-wrap gap-2">
              <button type="button" className={botaoVazado} onClick={() => setDia(amanha)}>Amanhã</button>
              <button type="button" className={botaoVazado} onClick={() => setDia(somarDias(hoje, 2))}>Em 2 dias</button>
              <button type="button" className={botaoVazado} onClick={() => setDia(proximaSegunda(hoje))}>Próxima segunda</button>
            </div>
            <div>
              <label htmlFor={`${idTitulo}-dia`} className="block mb-1 text-[13px] text-[#313130]">Voltar no dia</label>
              <input id={`${idTitulo}-dia`} type="date" className={campo} value={dia} min={amanha} onChange={(e) => setDia(e.target.value)} />
            </div>
            <div>
              <label htmlFor={`${idTitulo}-nota-adiar`} className="block mb-1 text-[13px] text-[#313130]">Anotação (opcional)</label>
              <textarea id={`${idTitulo}-nota-adiar`} className={campo} rows={2} maxLength={500} value={nota} onChange={(e) => setNota(e.target.value)}
                placeholder="ex.: pediu para chamar depois do dia 10" />
            </div>
            {erro && <p role="alert" className="text-[13px] text-[#c41c1c]">{erro}</p>}
            <div className="flex gap-2 justify-end pt-1">
              <button type="button" className={botaoVazado} onClick={onFechar}>Cancelar</button>
              <button type="submit" className={botaoCheio} disabled={!dia || enviando}>Adiar</button>
            </div>
          </form>
        )}

        {modo === "encerrar" && (
          <form
            className="mt-4 space-y-3"
            onSubmit={(e) => {
              e.preventDefault();
              if (!motivoValido) return;
              void executar(() => encerrarItem({ item, motivo: motivo as LostReasonCode, concorrente, nota, porLigacao }));
            }}
          >
            <p className="text-[13px] text-[#7b7b78]">O item sai da fila e o card dele vai para Perdido com esse motivo.</p>
            <div>
              <label htmlFor={`${idTitulo}-motivo`} className="block mb-1 text-[13px] text-[#313130]">Motivo</label>
              <select id={`${idTitulo}-motivo`} className={campo} value={motivo} onChange={(e) => setMotivo(e.target.value)}>
                <option value="">Escolha o motivo…</option>
                {LOST_REASONS.map((r) => <option key={r.code} value={r.code}>{r.label}</option>)}
              </select>
            </div>
            {motivo === "comprou_outro" && (
              <div>
                <label htmlFor={`${idTitulo}-concorrente`} className="block mb-1 text-[13px] text-[#313130]">Comprou de quem?</label>
                <input id={`${idTitulo}-concorrente`} className={campo} maxLength={120} value={concorrente} onChange={(e) => setConcorrente(e.target.value)} />
              </div>
            )}
            <div>
              <label htmlFor={`${idTitulo}-nota-encerrar`} className="block mb-1 text-[13px] text-[#313130]">Anotação (opcional)</label>
              <textarea id={`${idTitulo}-nota-encerrar`} className={campo} rows={2} maxLength={500} value={nota} onChange={(e) => setNota(e.target.value)} />
            </div>
            {erro && <p role="alert" className="text-[13px] text-[#c41c1c]">{erro}</p>}
            <div className="flex gap-2 justify-end pt-1">
              <button type="button" className={botaoVazado} onClick={onFechar}>Cancelar</button>
              <button type="submit" className={botaoCheio} disabled={!motivoValido || enviando}>Encerrar</button>
            </div>
          </form>
        )}

        {modo === "liguei" && (
          <div className="mt-4">
            {erro && <p role="alert" className="text-[13px] text-[#c41c1c] mb-2">{erro}</p>}
            <div className="flex justify-end">
              <button type="button" className={botaoVazado} onClick={onFechar}>Cancelar</button>
            </div>
          </div>
        )}
      </div>
    </div>
  );
}
