"use client";

import { useState } from "react";
import Link from "next/link";
import { ROTULO_GRUPO, type ItemCiclo } from "@/lib/alerta-ciclo";
import type { AlertasDeCiclo } from "@/lib/alerta-ciclo-leitura";
import { MOTIVOS_PERDIDO, type PedidoDeAcao } from "@/lib/alerta-ciclo-acao";
import { linhaDoCiclo } from "@/components/alerta-ciclo/texto";
import { telefoneLegivel, telefoneParaDiscar } from "@/components/fila-do-dia/texto";
import { useAlertaCiclo } from "@/components/alerta-ciclo/use-alerta-ciclo";

/**
 * Grupo "Passou do ciclo" no fim da fila do dia (decisões 34, A4, H63 e H64). Clientes
 * recorrentes, de private label e da Praça da Moça que passaram do ciclo de recompra. Nenhuma
 * mensagem automática: quem chama é o João. O cliente sai sozinho quando compra, quando o João
 * fala com ele pelo CRM ou quando ele usa um dos botões.
 */

const COR = "#b23c00";

const botaoCheio =
  "inline-flex items-center justify-center bg-[#111111] text-white px-[14px] py-2 rounded-[4px] text-[14px] min-h-[40px] hover:opacity-85 transition-opacity disabled:opacity-40";
const botaoVazado =
  "inline-flex items-center justify-center border border-[#dedbd6] text-[#313130] px-[14px] py-2 rounded-[4px] text-[14px] min-h-[40px] hover:border-[#111111] transition-colors disabled:opacity-40";
const campo = "bg-white border border-[#dedbd6] rounded-[4px] px-2 py-2 text-[14px] text-[#111111] min-h-[40px]";

type Aberto = null | "adiar" | "perdido";

function amanhaEmSaoPaulo(): string {
  const d = new Date(Date.now() + 86_400_000);
  return new Intl.DateTimeFormat("en-CA", { timeZone: "America/Sao_Paulo" }).format(d);
}

function Cliente({ item, onAcao }: { item: ItemCiclo; onAcao: (p: PedidoDeAcao) => Promise<void> }) {
  const [aberto, setAberto] = useState<Aberto>(null);
  const [ate, setAte] = useState("");
  const [motivo, setMotivo] = useState("");
  const [detalhe, setDetalhe] = useState("");
  const [salvando, setSalvando] = useState(false);
  const [falhou, setFalhou] = useState(false);
  const nome = item.nome ?? "Cliente sem nome";
  const discar = telefoneParaDiscar(item.telefone);

  async function enviar(pedido: PedidoDeAcao) {
    setSalvando(true);
    setFalhou(false);
    try {
      await onAcao(pedido);
      setAberto(null);
    } catch {
      setFalhou(true);
    } finally {
      setSalvando(false);
    }
  }

  const perdidoPronto = motivo !== "" && (motivo !== "outro" || detalhe.trim() !== "");

  return (
    <li className="bg-white border border-[#dedbd6] rounded-[8px] p-4">
      <div className="flex flex-col md:flex-row md:items-center gap-3">
        <div className="flex-1 min-w-0">
          <div className="flex flex-wrap items-center gap-x-2 gap-y-1 mb-1">
            <span className="inline-flex items-center gap-1.5 text-[11px] uppercase tracking-[0.6px] text-[#313130]">
              <span className="w-2 h-2 rounded-full" style={{ backgroundColor: COR }} aria-hidden="true" />
              <span>{ROTULO_GRUPO[item.grupo]}</span>
            </span>
            {item.so_telefone && (
              <span className="text-[11px] px-1.5 py-0.5 rounded-[4px] bg-[#fdecec] text-[#c41c1c]">Só telefone</span>
            )}
          </div>
          <p className="text-[15px] text-[#111111] truncate">
            {nome}
            {item.empresa && <span className="text-[#7b7b78]"> · {item.empresa}</span>}
          </p>
          <p className="text-[13px] text-[#7b7b78] mt-0.5 break-words">{linhaDoCiclo(item)}</p>
        </div>
        <div className="flex flex-wrap items-center gap-2 md:flex-shrink-0">
          {discar && (
            <a href={discar} className={botaoVazado} aria-label={`Ligar para ${nome}`}>
              Ligar&nbsp;<span className="tabular-nums">{telefoneLegivel(item.telefone)}</span>
            </a>
          )}
          {!item.so_telefone && (
            <Link href={`/conversas?lead_id=${item.lead_id}`} className={botaoVazado}>Abrir conversa</Link>
          )}
          <button type="button" className={botaoCheio} disabled={salvando}
            onClick={() => void enviar({ lead_id: item.lead_id, acao: "contato" })}>
            Falei com ele
          </button>
          <button type="button" className={botaoVazado} disabled={salvando} aria-expanded={aberto === "adiar"}
            onClick={() => setAberto(aberto === "adiar" ? null : "adiar")}>
            Adiar até…
          </button>
          <button type="button" className={botaoVazado} disabled={salvando} aria-expanded={aberto === "perdido"}
            onClick={() => setAberto(aberto === "perdido" ? null : "perdido")}>
            Perdido
          </button>
        </div>
      </div>

      {aberto === "adiar" && (
        <div className="mt-3 flex flex-wrap items-center gap-2">
          <label className="flex items-center gap-2 text-[13px] text-[#313130]">
            Adiar até
            <input type="date" className={campo} value={ate} min={amanhaEmSaoPaulo()} aria-label="Adiar até"
              onChange={(e) => setAte(e.target.value)} />
          </label>
          <button type="button" className={botaoCheio} disabled={!ate || salvando} aria-label="Confirmar adiamento"
            onClick={() => void enviar({ lead_id: item.lead_id, acao: "adiar", ate })}>
            Confirmar
          </button>
        </div>
      )}

      {aberto === "perdido" && (
        <div className="mt-3 flex flex-wrap items-center gap-2">
          <label className="flex items-center gap-2 text-[13px] text-[#313130]">
            Motivo
            <select className={campo} value={motivo} aria-label="Motivo" onChange={(e) => setMotivo(e.target.value)}>
              <option value="">Escolha…</option>
              {MOTIVOS_PERDIDO.map((m) => <option key={m.codigo} value={m.codigo}>{m.rotulo}</option>)}
            </select>
          </label>
          {motivo === "outro" && (
            <input type="text" className={`${campo} flex-1 min-w-[200px]`} maxLength={300} placeholder="Qual motivo"
              aria-label="Qual motivo" value={detalhe} onChange={(e) => setDetalhe(e.target.value)} />
          )}
          <button type="button" className={botaoCheio} disabled={!perdidoPronto || salvando} aria-label="Confirmar perdido"
            onClick={() => void enviar(motivo === "outro"
              ? { lead_id: item.lead_id, acao: "perdido", motivo, detalhe: detalhe.trim() }
              : { lead_id: item.lead_id, acao: "perdido", motivo })}>
            Confirmar
          </button>
        </div>
      )}

      {falhou && (
        <p role="alert" className="mt-2 text-[13px] text-[#c41c1c]">Não consegui salvar. Tente de novo.</p>
      )}
    </li>
  );
}

export function PassouDoCicloLista({
  dados, onAcao, erro = false,
}: {
  dados: AlertasDeCiclo;
  onAcao: (p: PedidoDeAcao) => Promise<void>;
  erro?: boolean;
}) {
  const c = dados.contagem;
  return (
    <section className="px-4 md:px-8 pb-6 max-w-5xl" aria-labelledby="passou-do-ciclo-titulo">
      <h2 id="passou-do-ciclo-titulo" style={{ letterSpacing: "-0.4px" }} className="text-[20px] font-normal text-[#111111]">
        Passou do ciclo <span className="text-[#7b7b78]">({dados.abertos.length})</span>
      </h2>
      <p className="text-[13px] text-[#7b7b78] mt-0.5 mb-3">
        Clientes que costumam recomprar e passaram do tempo normal deles. Nenhuma mensagem sai sozinha: chame você.
        O cliente sai daqui quando compra, quando você fala com ele pelo CRM ou quando usa um dos botões.
      </p>

      {dados.papel === "admin" && (
        <p data-testid="alerta-ciclo-resumo" className="mb-3 text-[13px] text-[#313130]">
          Contatados {c.contatado} · Adiados {c.adiado} · Perdidos {c.perdido} · No ciclo {c.no_ciclo} · Parados {c.parado}
          <span className="text-[#7b7b78]"> (parados: mais de 3 ciclos ou 180 dias sem pedido; ficam fora da fila)</span>
        </p>
      )}
      {erro && (
        <p role="status" className="mb-3 text-[13px] text-[#c41c1c]">
          Não consegui atualizar esta lista agora. O que está na tela é da última leitura.
        </p>
      )}

      {dados.abertos.length === 0 ? (
        <div className="bg-white border border-[#dedbd6] rounded-[8px] p-6 text-center">
          <p className="text-[15px] text-[#111111]">Nenhum cliente passou do ciclo.</p>
        </div>
      ) : (
        <ol className="space-y-2">
          {dados.abertos.map((item) => <Cliente key={item.lead_id} item={item} onAcao={onAcao} />)}
        </ol>
      )}
    </section>
  );
}

/** O grupo com a leitura: é o que a fila do dia mostra no fim. */
export function PassouDoCiclo() {
  const { dados, erro, carregando, acao } = useAlertaCiclo();
  if (!dados) {
    if (!erro && !carregando) return null;
    return (
      <p className="px-4 md:px-8 pb-6 text-[13px] text-[#7b7b78]" role="status">
        {erro ? "Não consegui ler os clientes que passaram do ciclo." : "Carregando os clientes que passaram do ciclo..."}
      </p>
    );
  }
  return <PassouDoCicloLista dados={dados} onAcao={acao} erro={erro} />;
}
