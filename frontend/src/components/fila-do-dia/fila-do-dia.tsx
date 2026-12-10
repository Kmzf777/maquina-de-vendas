"use client";

import { useState } from "react";
import Link from "next/link";
import { AcaoDialog, type ModoAcao } from "@/components/fila-do-dia/acao-dialog";
import { GRUPOS, ROTULO_GRUPO, type Grupo, type ItemFila } from "@/lib/fila-do-dia";
import type { FilaDoDia as Fila } from "@/lib/fila-do-dia-leitura";
import { rotuloSegmento } from "@/lib/repasse-popup";
import { linhaDoMotivo, telefoneLegivel, telefoneParaDiscar } from "@/components/fila-do-dia/texto";
import { useFilaDoDia } from "@/components/fila-do-dia/use-fila-do-dia";
import { PassouDoCiclo } from "@/components/alerta-ciclo/passou-do-ciclo";

/**
 * Fila do dia (decisões 28, 30, N53, H13): uma lista só, na ordem em que o vendedor deve atender.
 * Cada item abre a conversa e tem "Adiar" e "Desistir deste lead" (fatia 2, H2; "1 B" e "2 A" de 09/12:
 * sem "Liguei", porque o CRM não liga; desistir leva o card a Perdido com o motivo).
 */

const COR_GRUPO: Record<Grupo, string> = {
  cliente_esperando: "#ff5600",
  retorno: "#8a3ffc",
  repasse_novo: "#0b6bdf",
  repasse_atrasado: "#c41c1c",
  preso: "#7b7b78",
  proposta: "#0a8f3c",
};

const ROTULO_ACAO = { responder: "Responder", abrir_conversa: "Abrir conversa", ligar: "Telefone" } as const;

const botaoCheio =
  "inline-flex items-center justify-center bg-[#111111] text-white px-[14px] py-2 rounded-[4px] text-[14px] min-h-[40px] hover:opacity-85 transition-opacity";
const botaoVazado =
  "inline-flex items-center justify-center border border-[#dedbd6] text-[#313130] px-[14px] py-2 rounded-[4px] text-[14px] min-h-[40px] hover:border-[#111111] transition-colors";

const botaoAcao =
  "inline-flex items-center justify-center text-[13px] text-[#313130] px-3 py-1.5 min-h-[36px] rounded-[4px] border border-transparent hover:border-[#dedbd6] transition-colors";

function Item({
  item, posicao, agora, nomeVendedor, onAcao,
}: {
  item: ItemFila;
  posicao: number;
  agora: Date;
  nomeVendedor?: string;
  onAcao?: (modo: ModoAcao) => void;
}) {
  const conversa = `/conversas?lead_id=${item.lead_id}`;
  const discar = telefoneParaDiscar(item.telefone);
  const nome = item.nome ?? "Lead sem nome";
  return (
    <li className="bg-white border border-[#dedbd6] rounded-[8px] p-4 flex flex-col md:flex-row md:items-center gap-3">
      <div className="flex-1 min-w-0">
        <div className="flex flex-wrap items-center gap-x-2 gap-y-1 mb-1">
          <span className="text-[12px] text-[#7b7b78] tabular-nums">{posicao}</span>
          <span className="inline-flex items-center gap-1.5 text-[11px] uppercase tracking-[0.6px] text-[#313130]">
            <span className="w-2 h-2 rounded-full" style={{ backgroundColor: COR_GRUPO[item.grupo] }} aria-hidden="true" />
            <span>{ROTULO_GRUPO[item.grupo]}</span>
          </span>
          {item.atrasado && (
            <span className="text-[11px] px-1.5 py-0.5 rounded-[4px] bg-[#fdecec] text-[#c41c1c]">atrasado</span>
          )}
          {nomeVendedor && <span className="text-[11px] text-[#7b7b78]">· {nomeVendedor}</span>}
        </div>
        <p className="text-[15px] text-[#111111] truncate">
          {nome}
          {item.empresa && <span className="text-[#7b7b78]"> · {item.empresa}</span>}
          <span className="text-[#7b7b78]"> · {rotuloSegmento(item.segmento)}</span>
        </p>
        <p className="text-[13px] text-[#7b7b78] mt-0.5 break-words">{linhaDoMotivo(item, agora)}</p>
      </div>
      <div className="flex flex-wrap items-center gap-2 md:flex-shrink-0">
        {item.acao === "ligar" ? (
          <>
            {discar ? (
              // Pergunta 6, "2 A" (09/12): mostra o telefone, não "Ligar" (o CRM não liga; no celular o link disca).
              <a href={discar} className={botaoCheio} aria-label={`Telefone de ${nome}: ${telefoneLegivel(item.telefone)}`}>
                Telefone: <span className="tabular-nums">{telefoneLegivel(item.telefone)}</span>
              </a>
            ) : (
              <span className="text-[13px] text-[#c41c1c]">sem telefone</span>
            )}
            <Link href={conversa} className={botaoVazado}>Abrir conversa</Link>
          </>
        ) : (
          <Link href={conversa} className={botaoCheio}>{ROTULO_ACAO[item.acao]}</Link>
        )}
        {onAcao && (
          <span className="inline-flex flex-wrap items-center gap-1">
            <button type="button" className={botaoAcao} onClick={() => onAcao("adiar")}>Adiar</button>
            <button type="button" className={botaoAcao} onClick={() => onAcao("encerrar")}>Desistir deste lead</button>
          </span>
        )}
      </div>
    </li>
  );
}

export function FilaDoDiaLista({
  fila, agora, onTrocarVendedor, erro = false,
}: {
  fila: Fila;
  agora: Date;
  onTrocarVendedor?: (vendedor: string) => void;
  erro?: boolean;
}) {
  const admin = fila.papel === "admin";
  const nomes = new Map(fila.vendedores.map((v) => [v.id, v.nome]));
  // Item em que o vendedor acabou de agir sai na hora, sem esperar a fila reler.
  const [feitos, setFeitos] = useState<Set<string>>(() => new Set());
  const [caixa, setCaixa] = useState<{ item: ItemFila; modo: ModoAcao } | null>(null);
  const chave = (i: ItemFila) => `${i.vendedor_id}:${i.lead_id}`;
  const itens = fila.itens.filter((i) => !feitos.has(chave(i)));
  const mostrarVendedor = admin && fila.vendedor_id === null && fila.vendedores.length > 1;

  return (
    <div className="px-4 md:px-8 py-4 md:py-6 max-w-5xl">
      <div className="flex flex-wrap items-end justify-between gap-3 mb-4">
        <div>
          <h2 style={{ letterSpacing: "-0.4px" }} className="text-[20px] font-normal text-[#111111]">
            Fila do dia <span className="text-[#7b7b78]">({itens.length})</span>
          </h2>
          <p className="text-[13px] text-[#7b7b78] mt-0.5">
            Atenda de cima para baixo. O item sai sozinho quando você responde, adia ou desiste do lead.
            {fila.atrasados > 0 && <span className="text-[#c41c1c]"> {fila.atrasados} fora do prazo.</span>}
          </p>
        </div>
        {admin && (
          <label className="flex items-center gap-2 text-[13px] text-[#7b7b78]">
            <span id="fila-seletor">Ver a fila de</span>
            <select
              aria-labelledby="fila-seletor"
              aria-label="Ver a fila de"
              value={fila.vendedor_id ?? "todos"}
              onChange={(e) => onTrocarVendedor?.(e.target.value)}
              className="bg-white border border-[#dedbd6] rounded-[4px] px-2 py-2 text-[14px] text-[#111111]"
            >
              <option value="todos">Todos</option>
              {fila.vendedores.map((v) => <option key={v.id} value={v.id}>{v.nome}</option>)}
            </select>
          </label>
        )}
      </div>

      <div className="flex flex-wrap gap-x-5 gap-y-1 mb-4 text-[13px] text-[#313130]">
        {GRUPOS.map((g) => (
          <span key={g} className="inline-flex items-center gap-1.5">
            <span className="w-2 h-2 rounded-full" style={{ backgroundColor: COR_GRUPO[g] }} aria-hidden="true" />
            {ROTULO_GRUPO[g]} <span className="tabular-nums text-[#111111]">{fila.contagem[g]}</span>
          </span>
        ))}
      </div>

      {erro && (
        <p role="status" className="mb-3 text-[13px] text-[#c41c1c]">
          Não consegui atualizar a fila agora. O que está na tela é da última leitura.
        </p>
      )}
      {fila.cortada && (
        <p role="status" className="mb-3 text-[13px] text-[#c41c1c]">
          A fila passou de 1.000 linhas: pode haver itens fora desta lista. Avise o administrador.
        </p>
      )}

      {itens.length === 0 ? (
        <div className="bg-white border border-[#dedbd6] rounded-[8px] p-8 text-center">
          <p className="text-[15px] text-[#111111]">Fila em dia.</p>
          <p className="text-[13px] text-[#7b7b78] mt-1">Ninguém esperando resposta, nenhum repasse parado, nenhuma proposta para ligar.</p>
        </div>
      ) : (
        <ol className="space-y-2">
          {itens.map((item, i) => (
            <Item
              key={chave(item)}
              item={item}
              posicao={i + 1}
              agora={agora}
              nomeVendedor={mostrarVendedor ? nomes.get(item.vendedor_id) : undefined}
              onAcao={(modo) => setCaixa({ item, modo })}
            />
          ))}
        </ol>
      )}

      {caixa && (
        <AcaoDialog
          key={`${chave(caixa.item)}:${caixa.modo}`}
          item={caixa.item}
          modoInicial={caixa.modo}
          agora={agora}
          onFechar={() => setCaixa(null)}
          onFeito={() => {
            setFeitos((atual) => new Set(atual).add(chave(caixa.item)));
            setCaixa(null);
          }}
        />
      )}

      <p className="text-[12px] text-[#7b7b78] mt-4">
        Item adiado volta sozinho no dia marcado, em &quot;Retorno marcado&quot;. Ficam fora da fila: repasses com mais de 14 dias e cards parados em &quot;Em atenção&quot; (são da cadência
        automática), quem pediu para não receber mensagem e a Blacklist.
      </p>
    </div>
  );
}

/** A fila com a busca: é o que a página "Funis de venda" mostra na primeira aba. */
export function FilaDoDia() {
  const [vendedor, setVendedor] = useState<string | null>(null);
  const { fila, carregando, erro } = useFilaDoDia(vendedor);

  // S16 (H63): o grupo "Passou do ciclo" vem no fim da fila, com leitura própria.
  return (
    <>
      {fila ? (
        <FilaDoDiaLista fila={fila} agora={new Date()} erro={erro} onTrocarVendedor={setVendedor} />
      ) : (
        <div className="px-4 md:px-8 py-10 text-[14px] text-[#7b7b78]" role="status">
          {carregando ? "Carregando a fila..." : "Não consegui ler a fila agora. Tente recarregar a página."}
        </div>
      )}
      <PassouDoCiclo />
    </>
  );
}
